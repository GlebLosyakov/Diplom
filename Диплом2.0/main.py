# python -m uvicorn main:app --reload

import csv
import math
import random
import numpy as np
from io import StringIO
from typing import List

from fastapi import FastAPI, Depends, Request, Response, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from scipy import stats
import httpx
from bs4 import BeautifulSoup
# Импорты твоих модулей
from analytics import calculate_ab_results
import models
from models import Event, Experiment, UIChange, Base
from engine import get_smart_variation, get_variation
import re

# --- ИНИЦИАЛИЗАЦИЯ API ---
app = FastAPI(title="A/B Testing Platform API")

# --- НАСТРОЙКИ БАЗЫ ДАННЫХ ---
SQLALCHEMY_DATABASE_URL = "sqlite:///./ab_test.db"
engine = create_engine(
    SQLALCHEMY_DATABASE_URL, 
    connect_args={"check_same_thread": False, "timeout": 30} # Добавь timeout
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Создание таблиц при запуске
models.Base.metadata.create_all(bind=engine)

# --- МИДЛВЕР И СТАТИКА ---
# Теперь app уже создан, можно настраивать
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# Подключаем папку со статикой (админка)
app.mount("/static", StaticFiles(directory="static"), name="static")

# --- МОДЕЛИ ДАННЫХ (Pydantic) ---
class SiteCreate(BaseModel):
    name: str
    domain: str

class ExperimentCreate(BaseModel):
    name: str
    site_id: int = 1
    selector: str
    change_type: str  # 'text' или 'style'
    value_a: str
    value_b: str
    traffic_split: float = 1.0 
    algorithm: str = "epsilon_greedy"
    epsilon: float = 0.1
    expected_cr: float = 10.0

class UIChangeCreate(BaseModel):
    experiment_name: str
    selector: str
    change_type: str
    value_a: str
    value_b: str
    element_type: str = "button" # Новое поле
    element_text: str = ""       # Новое поле

class EventLog(BaseModel):
    user_id: str
    experiment_name: str
    variation: str
    event_type: str 
class ParseRequest(BaseModel):
    url: str

class WebsiteRequest(BaseModel):
    url: str

class EventCreate(BaseModel):
    user_id: str
    experiment_name: str
    variation: str
    event_type: str  # 'view' или 'click'

class LogEventRequest(BaseModel):
    user_id: str
    experiment_name: str
    variation: str
    event_type: str


# --- ЗАВИСИМОСТИ ---
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def get_device_type(user_agent: str) -> str:
    ua = user_agent.lower()
    if any(ind in ua for ind in ["iphone", "ipad", "android", "mobile"]):
        return "mobile"
    return "desktop"

# --- ЭНДПОИНТЫ ---

@app.get("/stats")
def get_stats(db: Session = Depends(get_db)):
    return db.query(models.Stats).all()

# ОСТАВЬ ТОЛЬКО ЭТОТ ВАРИАНТ (удали все остальные log_event)
@app.post("/log_event")
async def log_event(request: LogEventRequest, db: Session = Depends(get_db)):
    # 1. Проверяем, существует ли такой эксперимент
    exp = db.query(Experiment).filter(Experiment.name == request.experiment_name).first()
    if not exp:
        raise HTTPException(status_code=404, detail="Эксперимент не найден")

    # 2. Сохраняем событие (просмотр или клик) в базу
    new_event = Event(
        user_id=request.user_id,
        experiment_id=exp.id,
        variation=request.variation,
        event_type=request.event_type
    )
    db.add(new_event)
    db.commit()
    return {"status": "success", "event_id": new_event.id}

def is_valid_url(url: str) -> bool:
    # Регулярное выражение для проверки базового формата URL
    regex = re.compile(
        r'^https?://' 
        r'(?:(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+[A-Z]{2,6}\.?|' 
        r'localhost|' 
        r'\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})' 
        r'(?::\d+)?' 
        r'(?:/?|[/?]\S+)$', re.IGNORECASE)
    return re.match(regex, url) is not None


"""@app.get("/stats/{name}")
def get_stats(name: str, db: Session = Depends(get_db)):
    exp = db.query(Experiment).filter(Experiment.name == name).first()
    if not exp:
        raise HTTPException(status_code=404, detail="Тест не найден")
    
    def get_metrics(var):
        views = db.query(Event).filter(Event.experiment_id==exp.id, Event.variation==var, Event.event_type=="view").count()
        clicks = db.query(Event).filter(Event.experiment_id==exp.id, Event.variation==var, Event.event_type=="click").count()
        return views, clicks

    v_a, c_a = get_metrics("A")
    v_b, c_b = get_metrics("B")
    
    # Вызов расчета из analytics.py
    results = calculate_ab_results(v_a, c_a, v_b, c_b)
    
    return {
        "variants": {
            "A": {"cr": results["cr_a"], "error_margin": 2.0}, # error_margin можно добавить в analytics.py
            "B": {"cr": results["cr_b"], "error_margin": 2.5}
        },
        "statistics": {
            "significant": results.get("p_value", 1.0) < 0.05,
            "lift": results["lift"]
        }
    }"""

@app.get("/client_config")
async def get_config(url: str, user_id: str, db: Session = Depends(get_db)):
    # Находим активные эксперименты, подходящие под URL сайта
    # В реальности тут может быть поиск по домену или регулярному выражению
    experiments = db.query(Experiment).filter(
        Experiment.status == "active"
    ).all()
    
    active_exps = []
    
    for exp in experiments:
        # Решаем, какой вариант показать пользователю
        variant = get_smart_variation(user_id, exp.name, db)
        
        changes = db.query(UIChange).filter(UIChange.experiment_id == exp.id).all()
        
        active_exps.append({
            "id": exp.id,
            "name": exp.name,
            "variant": variant,
            "changes": [
                {
                    "selector": c.selector,
                    "type": c.change_type,
                    "value": c.value_b if variant == "B" else c.value_a
                } for c in changes
            ]
        })
        
    return {"active_experiments": active_exps}

# Добавляем недостающий эндпоинт аналитики для графиков
@app.get("/analytics/{exp_name}")
def get_detailed_analytics(exp_name: str, db: Session = Depends(get_db)):
    # Загружаем данные из БД
    stats_data = db.query(models.Stats).filter(models.Stats.experiment_name == exp_name).all()
    
    if not stats_data:
        return {"error": "No data"}

    s_a = next((s for s in stats_data if s.variation == 'A'), None)
    s_b = next((s for s in stats_data if s.variation == 'B'), None)

    def calc_metrics(s):
        if not s or s.views == 0: return {"views": 0, "clicks": 0, "cr": 0, "error_margin": 0}
        cr = s.clicks / s.views
        # Доверительный интервал (95%)
        error_margin = 1.96 * math.sqrt((cr * (1 - cr)) / s.views)
        return {
            "views": s.views, 
            "clicks": s.clicks, 
            "cr": round(cr * 100, 2),
            "low": round((cr - error_margin) * 100, 2),
            "high": round((cr + error_margin) * 100, 2)
        }

    res_a = calc_metrics(s_a)
    res_b = calc_metrics(s_b)
    
    # Расчет значимости (Z-test)
    significant = False
    p_value = 1.0
    lift = 0
    if s_a and s_b and s_a.views > 0 and s_b.views > 0:
        p1, p2 = s_a.clicks / s_a.views, s_b.clicks / s_b.views
        lift = ((p2 - p1) / p1 * 100) if p1 > 0 else 0
        
        combined_p = (s_a.clicks + s_b.clicks) / (s_a.views + s_b.views)
        if 0 < combined_p < 1:
            se = math.sqrt(combined_p * (1 - combined_p) * (1/s_a.views + 1/s_b.views))
            z_score = (p2 - p1) / se
            p_value = stats.norm.sf(abs(z_score)) * 2
            significant = p_value < 0.05

    return {
        "experiment_name": exp_name,
        "variants": {"A": res_a, "B": res_b},
        "statistics": {
            "lift": round(lift, 2),
            "p_value": round(p_value, 4),
            "significant": significant,
            "confidence": round((1 - p_value) * 100, 1) if significant else 0
        }
    }


@app.get("/calculate_sample_size")
def calculate_sample_size(baseline_cr: float, mde: float, alpha: float = 0.05, power: float = 0.8):
    p1, p2 = baseline_cr / 100, (baseline_cr + mde) / 100
    if p1 <= 0 or p2 >= 1: return {"error": "Некорректные значения"}
    z_alpha, z_beta = 1.96, 0.84
    avg_p = (p1 + p2) / 2
    n = (2 * (z_alpha + z_beta)**2 * avg_p * (1 - avg_p)) / (p1 - p2)**2
    return {"sample_size_per_variant": math.ceil(n), "total_sample_size": math.ceil(n) * 2}

# --- РАБОТА С САЙТАМИ ---

@app.post("/sites")
async def create_site(data: SiteCreate, db: Session = Depends(get_db)):
    # 1. Проверка формата
    if not is_valid_url(data.domain):
        raise HTTPException(status_code=400, detail="Неверный формат URL. Используйте http:// или https://")
    
    # 2. Проверка доступности (опционально, но полезно для диплома)
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(data.domain, timeout=5.0)
            if response.status_code >= 400:
                # Мы не блокируем создание, но предупреждаем
                print(f"Предупреждение: Сайт {data.domain} вернул статус {response.status_code}")
    except Exception:
        raise HTTPException(status_code=400, detail="Сайт недоступен. Проверьте правильность URL.")

    # Создание сайта (твой существующий код)
    import uuid
    api_key = str(uuid.uuid4())
    new_site = models.Site(name=data.name, domain=data.domain, api_key=api_key)
    db.add(new_site)
    db.commit()
    db.refresh(new_site)
    return new_site

@app.get("/sites")
def get_sites(db: Session = Depends(get_db)):
    return db.query(models.Site).all()

# --- ОБНОВЛЕННОЕ СОЗДАНИЕ ЭКСПЕРИМЕНТА ---

@app.post("/experiments")
def create_experiment(data: ExperimentCreate, db: Session = Depends(get_db)):
    # 1. Проверяем или создаем сайт
    site = db.query(models.Site).filter(models.Site.id == data.site_id).first()
    if not site:
        site = models.Site(name="Тестовый сайт", domain="localhost", api_key="12345")
        db.add(site)
        db.commit()

    # 2. Создаем сам эксперимент
    new_exp = models.Experiment(
        site_id=site.id,
        name=data.name,
        traffic_split=data.traffic_split,
        algorithm=data.algorithm,
        epsilon=data.epsilon,
        status="active"
    )
    db.add(new_exp)
    db.commit()
    db.refresh(new_exp)

    # 3. ДОБАВЛЕНО: Сохраняем изменения для страницы (селектор, текст, стили)
    ui_change = models.UIChange(
        experiment_id=new_exp.id,
        selector=data.selector,
        change_type=data.change_type,
        value_a=data.value_a,
        value_b=data.value_b,
        element_type="auto",
        element_text=data.value_a
    )
    db.add(ui_change)
    db.commit()

    return new_exp

@app.get("/experiments")
def list_experiments(db: Session = Depends(get_db)):
    return db.query(models.Experiment).all()

@app.delete("/experiments/{name}")
def delete_experiment(name: str, db: Session = Depends(get_db)):
    exp = db.query(models.Experiment).filter(models.Experiment.name == name).first()
    if exp:
        db.delete(exp)
        db.commit()
    return {"status": "deleted"}

@app.post("/parse_elements")
async def parse_elements(request: ParseRequest):
    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(request.url, timeout=10.0)
            
        if response.status_code != 200:
            raise HTTPException(status_code=400, detail="Не удалось загрузить страницу")
            
        soup = BeautifulSoup(response.text, 'html.parser')
        elements = []
        
        # Ищем интерактивные теги: кнопки, ссылки, заголовки
        tags_to_find = ['button', 'a', 'h1', 'h2', 'span']
        
        for tag_name in tags_to_find:
            for found in soup.find_all(tag_name):
                # Пропускаем пустые элементы
                text = found.get_text(strip=True)
                if not text: continue
                
                # Генерируем селектор (id или class)
                selector = ""
                if found.get('id'):
                    selector = f"#{found.get('id')}"
                elif found.get('class'):
                    selector = "." + ".".join(found.get('class'))
                else:
                    # Если нет ни id, ни класса, используем просто тег
                    selector = tag_name

                elements.append({
                    "text": text[:50], # Ограничим длину текста
                    "selector": selector,
                    "type": tag_name
                })
        
        return {"url": request.url, "elements": elements[:30]} # Возвращаем первые 30 находок
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ошибка парсинга: {str(e)}")

@app.get("/client_config/{name}")
def get_config(name: str, user_id: str, db: Session = Depends(get_db)):
    exp = db.query(Experiment).filter(Experiment.name == name).first()
    if not exp:
        raise HTTPException(status_code=404, detail="Эксперимент не найден")
    
    # Выбираем вариант (используем "умное" распределение из engine.py)
    variant = get_smart_variation(user_id, name, db) #
    
    changes = db.query(UIChange).filter(UIChange.experiment_id == exp.id).all()
    
    return {
        "variant": variant,
        "changes": [
            {
                "selector": c.selector,
                "type": c.change_type,
                "value": c.value_b if variant == "B" else c.value_a
            } for c in changes
        ]
    }




# Добавьте этот эндпоинт в main.py

@app.get("/stats/{exp_name}")
async def get_experiment_stats(exp_name: str, db: Session = Depends(get_db)):
    # Находим эксперимент
    exp = db.query(Experiment).filter(Experiment.name == exp_name).first()
    if not exp:
        raise HTTPException(status_code=404, detail="Эксперимент не найден")

    # Считаем просмотры и клики для каждого варианта
    def count_events(variation, event_type):
        return db.query(Event).filter(
            Event.experiment_id == exp.id,
            Event.variation == variation,
            Event.event_type == event_type
        ).count()

    views_a = count_events("A", "view")
    clicks_a = count_events("A", "click")
    views_b = count_events("B", "view")
    clicks_b = count_events("B", "click")

    # Вызываем расчеты из analytics.py
    from analytics import calculate_ab_results
    results = calculate_ab_results(views_a, clicks_a, views_b, clicks_b)

    return {
    "experiment": exp_name,
    "variants": {
        "A": {"views": views_a, "clicks": clicks_a, "cr": results["cr_a"]},
        "B": {"views": views_b, "clicks": clicks_b, "cr": results["cr_b"]} # Теперь cr_b будет существовать
    },
    "statistics": {
        "p_value": results["p_value"],
        "significant": results["is_significant"]
    }
}

@app.post("/scrape_website")
async def scrape_website(request: WebsiteRequest):
    try:
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        async with httpx.AsyncClient() as client:
            response = await client.get(request.url, headers=headers, timeout=10.0)
            
        soup = BeautifulSoup(response.text, 'html.parser')
        elements = []
        
        # Ищем всё, что может быть целью теста
        for tag in soup.find_all(['button', 'a', 'h1', 'h2', 'span', 'div']):
            text = tag.get_text(strip=True)
            if not text or len(text) > 100: continue # Пропускаем пустые или слишком длинные
            
            # Генерируем максимально точный селектор
            if tag.get('id'):
                selector = f"#{tag.get('id')}"
            elif tag.get('class'):
                selector = f"{tag.name}.{'.'.join(tag.get('class'))}"
            else:
                selector = tag.name

            elements.append({
                "text": text,
                "selector": selector,
                "type": tag.name
            })
            
        return {"url": request.url, "elements": elements[:50]} # Возвращаем топ-50 элементов
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get('/favicon.ico', include_in_schema=False)
async def favicon():
    return Response(status_code=204)

@app.post("/create_experiment")
async def create_experiment(data: dict, db: Session = Depends(get_db)):
    # 1. Создаем сам эксперимент
    new_exp = Experiment(
        name=data['name'],
        status="active"
    )
    db.add(new_exp)
    db.commit()
    db.refresh(new_exp)
    
    # 2. Привязываем изменения UI
    change = UIChange(
        experiment_id=new_exp.id,
        selector=data['selector'],
        change_type="text", # Для простоты пока меняем только текст
        value_a=data['original_text'],
        value_b=data['variant_b_text']
    )
    db.add(change)
    db.commit()
    return {"status": "success", "experiment_id": new_exp.id}


# Запуск сервера
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)