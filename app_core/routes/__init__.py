from app_core.routes.alert_routes import register_routes as register_alert_routes
from app_core.routes.api_routes import register_routes as register_api_routes
from app_core.routes.availability_report_routes import register_routes as register_availability_report_routes
from app_core.routes.auth_routes import register_routes as register_auth_routes
from app_core.routes.computer_routes import register_routes as register_computer_routes
from app_core.routes.config_routes import register_routes as register_config_routes
from app_core.routes.group_routes import register_routes as register_group_routes
from app_core.routes.health_routes import register_routes as register_health_routes
from app_core.routes.inventory_routes import register_routes as register_inventory_routes
from app_core.routes.inventory_management_routes import register_routes as register_inventory_management_routes
from app_core.routes.main_routes import register_routes as register_main_routes
from app_core.routes.ping_report_routes import register_routes as register_ping_report_routes
from app_core.routes.user_routes import register_routes as register_user_routes
from app_core.routes.vnc_routes import register_routes as register_vnc_routes
from app_core.routes.wallboard_session_routes import register_routes as register_wallboard_session_routes


def register_routes(app) -> None:
    register_health_routes(app)
    register_inventory_routes(app)
    register_inventory_management_routes(app)
    register_auth_routes(app)
    register_main_routes(app)
    register_alert_routes(app)
    register_ping_report_routes(app)
    register_availability_report_routes(app)
    register_config_routes(app)
    register_user_routes(app)
    register_group_routes(app)
    register_api_routes(app)
    register_computer_routes(app)
    register_vnc_routes(app)
    register_wallboard_session_routes(app)