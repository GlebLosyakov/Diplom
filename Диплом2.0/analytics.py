from scipy import stats
import pandas as pd

# analytics.py

def calculate_ab_results(count_a, clicks_a, count_b, clicks_b):
    # Конверсия (CR) для каждого варианта
    cr_a = clicks_a / count_a if count_a > 0 else 0
    cr_b = clicks_b / count_b if count_b > 0 else 0
    
    # Относительный подъем (lift)
    lift = (cr_b - cr_a) / cr_a if cr_a > 0 else 0
    
    # ПРОВЕРКА: Если данных слишком мало, не мучаем статистику
    # Нужно хотя бы по одному событию каждого типа, чтобы тест не падал
    if count_a < 1 or count_b < 1 or (clicks_a + clicks_b) < 1:
        return {
            "cr_a": float(cr_a * 100),
            "cr_b": float(cr_b * 100),
            "p_value": 1.0,
            "is_significant": False,
            "error": "Insufficient data"
        }

    # Строим таблицу сопряженности: [клики, не-клики]
    # Используем max(0, ...), чтобы избежать отрицательных чисел при сбоях
    obs = [
        [clicks_a, max(0, count_a - clicks_a)], 
        [clicks_b, max(0, count_b - clicks_b)]
    ]
    
    try:
        # Используем критерий Хи-квадрат
        chi2, p_value, dof, ex = stats.chi2_contingency(obs)
        
        return {
            "cr_a": float(cr_a * 100),
            "cr_b": float(cr_b * 100),
            "p_value": float(p_value),
            "is_significant": bool(p_value < 0.05)
        }
    except ValueError:
        # Если данные все равно некорректны для теста
        return {
            "cr_a": float(cr_a * 100),
            "cr_b": float(cr_b * 100),
            "p_value": 1.0,
            "is_significant": False
        }

# Пример теста:
# Вариант А: 1000 показов, 50 кликов (5%)
# Вариант B: 1000 показов, 80 кликов (8%)
result = calculate_ab_results(1000, 50, 1000, 80)
print(f"Результат теста: {result}")