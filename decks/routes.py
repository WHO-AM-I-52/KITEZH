# -*- coding: utf-8 -*-
"""Маршруты модуля подборок площадок (decks).

Пока только страница-заглушка «База площадок»: библиотека площадок,
версии и фильтры добавляются следующими коммитами этапа 4.
"""
from flask import Blueprint, render_template

from core.auth_utils import login_required

decks_bp = Blueprint('decks', __name__, url_prefix='/decks',
                     template_folder='templates')


@decks_bp.route('/')
@login_required
def index():
    """Список площадок библиотеки (заглушка: библиотека пока пуста)."""
    return render_template('decks/list.html', sites=[])
