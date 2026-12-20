"""Exercise profile persistence, isolation and ranking against the running app."""
import re
from favorites_smoke_test import account, browser, request


def main():
    guest = browser()
    assert 'name="password"' in request(guest, '/profile')
    assert 'name="password"' in request(guest, '/recommendations')
    request(guest, '/profile', 'POST', {}, expected=401)
    a, ta = account()
    b, tb = account()
    assert 'data-profile-empty' in request(a, '/recommendations')
    assert 'Профиль пока не заполнен' in request(a, '/account')
    fields = {'title': 'Python', 'work_format': 'remote', 'csrf_token': ta}
    request(a, '/profile', 'POST', {**fields, 'csrf_token': tb}, expected=403)
    request(a, '/profile', 'POST', {**fields, 'salary_min': '-1'}, expected=422)
    request(a, '/profile', 'POST', {**fields, 'experience_level': 'admin'}, expected=422)
    summary = request(a, '/profile', 'POST', fields)
    assert 'Профиль сохранён' in summary
    assert '<dd>Python</dd>' in summary and '<dd>Удалённо</dd>' in summary
    assert '<dd>Python</dd>' not in request(b, '/account')
    assert 'Профиль пока не заполнен' in request(b, '/account')
    assert 'value="Python"' in request(a, '/profile')
    assert 'value="Python"' not in request(b, '/profile')
    assert 'data-profile-empty' in request(b, '/recommendations')
    ranked = request(a, '/recommendations')
    scores = [int(x) for x in re.findall(r'data-match-score="(\d+)"', ranked)]
    assert scores and scores[0] == 100 and scores == sorted(scores, reverse=True), scores
    assert 'Python-разработчик' in ranked
    assert 'Совпадает: Должность, Формат работы</p>' in ranked
    assert 'Совпадает: Должность, Формат работы.' not in ranked
    assert 'Python-разработчик' in request(a, '/recommendations')
    skills = {'skills': ' Python, SQL, Python, C++, , C# ', 'csrf_token': ta}
    assert '<dd>Python, SQL, C++, C#</dd>' in request(a, '/profile', 'POST', skills)
    assert 'Python, SQL, C++, C#' in request(a, '/profile')
    assert 'Python, SQL, C++, C#' not in request(b, '/account')
    assert 'Python-разработчик' in request(a, '/recommendations')
    summary = request(a, '/profile', 'POST', {'csrf_token': ta})
    assert 'Профиль сохранён' in summary
    assert 'Профиль пока не заполнен' in summary
    assert 'data-profile-empty' in request(a, '/recommendations')
    print('Personalization smoke test passed')


if __name__ == '__main__':
    main()
