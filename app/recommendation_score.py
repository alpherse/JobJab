"""Deterministic weighted matching. Scores describe matching preferences, not hiring odds."""
import re
from decimal import Decimal
from fractions import Fraction

WEIGHTS = {'title': 30, 'skills': 25, 'experience_level': 15, 'region': 10, 'work_format': 10, 'salary_min': 10}
LABELS = {'title': 'Должность', 'skills': 'Навыки', 'experience_level': 'Опыт', 'region': 'Регион', 'work_format': 'Формат работы', 'salary_min': 'Зарплата'}


def normalize(value):
    return ' '.join((value or '').casefold().replace('ё', 'е').split())


def words(value):
    return set(re.findall(r'[\w+#.]+', normalize(value)))


def contains(text, phrase):
    return bool(re.search(r'(?<!\w)' + re.escape(phrase) + r'(?![\w+#])', text))


def match(profile, vacancy):
    scores = {}
    if profile.get('title'):
        desired = words(profile['title'])
        scores['title'] = Fraction(len(desired & words(vacancy.title)), len(desired)) if desired else Fraction(0)
    if profile.get('skills'):
        skills = {normalize(s) for s in profile['skills'].split(',')} - {''}
        text = normalize(vacancy.title + ' ' + (vacancy.description or ''))
        scores['skills'] = Fraction(sum(contains(text, s) for s in skills), len(skills)) if skills else Fraction(0)
    for field in ('experience_level', 'region', 'work_format'):
        if profile.get(field):
            actual = getattr(vacancy, field)
            if field == 'work_format' and actual == 'office':
                actual = 'onsite'
            scores[field] = Fraction(int(normalize(profile[field]) == normalize(actual)))
    if profile.get('salary_min'):
        # Do not compare different currencies; missing salary earns no points.
        upper = vacancy.salary_max if vacancy.salary_max is not None else vacancy.salary_min
        scores['salary_min'] = Fraction(int(vacancy.salary_currency == 'RUB' and upper is not None and upper >= Decimal(profile['salary_min'])))
    total = sum(WEIGHTS[key] for key in scores)
    score = sum(WEIGHTS[key] * value for key, value in scores.items()) / total if total else Fraction(0)
    reasons = [LABELS[key] for key, value in scores.items() if value == 1]
    partial = [LABELS[key] for key, value in scores.items() if 0 < value < 1]
    return score, reasons, partial
