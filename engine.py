import hashlib
import random
from sqlalchemy.orm import Session
from models import Event, Experiment 

# --- НОВАЯ ФУНКЦИЯ (Умное распределение) ---
def get_smart_variation(user_id: str, exp_name: str, db: Session):
    exp = db.query(Experiment).filter(Experiment.name == exp_name).first()
    if not exp:
        return "A"

    epsilon = 0.1 
    if random.random() < epsilon:
        return "A" if random.random() < 0.5 else "B"

    def get_cr(variant):
        views = db.query(Event).filter(
            Event.experiment_id == exp.id, 
            Event.variation == variant, 
            Event.event_type == "view"
        ).count()
        clicks = db.query(Event).filter(
            Event.experiment_id == exp.id, 
            Event.variation == variant, 
            Event.event_type == "click"
        ).count()
        return clicks / views if views > 0 else 0

    cr_a = get_cr("A")
    cr_b = get_cr("B")

    return "B" if cr_b > cr_a else "A"

# --- СТАРАЯ ФУНКЦИЯ (Хеширование), которую требует main.py ---
def get_variation(user_id: str, exp_name: str):
    # Простое детерминированное распределение 50/50 через хеш
    hash_input = (user_id + exp_name).encode()
    hash_value = int(hashlib.md5(hash_input).hexdigest(), 16)
    return "A" if hash_value % 2 == 0 else "B"