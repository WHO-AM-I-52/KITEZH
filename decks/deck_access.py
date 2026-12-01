# -*- coding: utf-8 -*-
# decks/deck_access.py — права на правку подборки обращения (без Flask).
#
# Просмотр подборки доступен всем вошедшим. Править можно только в двух
# статусах обращения:
#   in_progress  («В работе»)   — исполнитель, ответственный, соисполнители;
#   under_review («На проверке») — проверяющий текущего шага.
# В обоих статусах правят также admin, manager и пользователи с правом
# can_edit_others. В остальных статусах подборка только для просмотра.

EDIT_STATUSES = ('in_progress', 'under_review')

REQUEST_STATUS_LABELS = {
    'draft': 'Черновик',
    'registered': 'Зарегистрировано',
    'in_progress': 'В работе',
    'under_review': 'На проверке',
    'ready_to_send': 'Готово к отправке',
    'sent_to_applicant': 'Документы отправлены',
    'closed': 'Обращение закрыто',
}


def deck_access(conn, request_id, user_id, role, can_edit_others=False):
    """Права пользователя на подборку обращения.

    Возвращает None, если обращения нет, иначе словарь:
    {'status': код статуса, 'can_edit': bool, 'reason': почему нельзя}.
    """
    req = conn.execute(
        "SELECT id, status, assigned_to, responsible_id, reviewer_id "
        "FROM requests WHERE id=?", (request_id,)).fetchone()
    if req is None:
        return None
    status = req['status']
    result = {'status': status, 'can_edit': False, 'reason': ''}
    if status not in EDIT_STATUSES:
        result['reason'] = (
            'Подборку можно править только в статусах «В работе» '
            'и «На проверке»')
        return result

    if role in ('admin', 'manager') or can_edit_others:
        allowed = True
    elif status == 'in_progress':
        allowed = user_id in (req['assigned_to'], req['responsible_id'])
        if not allowed:
            allowed = conn.execute(
                "SELECT 1 FROM request_coexecutors "
                "WHERE request_id=? AND user_id=?",
                (request_id, user_id)).fetchone() is not None
        if not allowed:
            result['reason'] = (
                'Подборку правят исполнитель, ответственный '
                'и соисполнители обращения')
    else:
        allowed = req['reviewer_id'] is not None and user_id == req['reviewer_id']
        if not allowed:
            result['reason'] = 'На проверке подборку правит проверяющий'
    result['can_edit'] = bool(allowed)
    return result
