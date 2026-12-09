# -*- coding: utf-8 -*-
# routes/investmap_routes.py — точка входа раздела «Инвестплощадки».
#
# Маршруты разделены по модулям, все они регистрируются на одном
# Blueprint 'investmap' (routes/investmap_bp.py), поэтому имена endpoint
# вида investmap.<функция> и вызовы url_for в шаблонах не изменились:
#   investmap_dashboard_routes — главная и дашборд
#   investmap_monitor_routes   — мониторинг API-снимков
#   investmap_registry_routes  — реестр отслеживаемых карточек
#   investmap_rules_routes     — правила рекомендаций
#   investmap_updates_routes   — квартальная актуализация
#
# Импорт модулей нужен ради побочного эффекта: при импорте они
# регистрируют свои маршруты на investmap_bp. app.py по-прежнему
# импортирует investmap_bp из этого файла.

from routes.investmap_bp import investmap_bp
from routes import investmap_dashboard_routes  # noqa: F401
from routes import investmap_monitor_routes  # noqa: F401
from routes import investmap_registry_routes  # noqa: F401
from routes import investmap_rules_routes  # noqa: F401
from routes import investmap_updates_routes  # noqa: F401

__all__ = ["investmap_bp"]
