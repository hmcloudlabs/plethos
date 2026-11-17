from pathlib import Path
from fastapi.templating import Jinja2Templates

from auth import add_csrf_token, add_permissions
from config import config
from permissions import Action
from utils import is_taken_over_cluster

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATES_DIR = BASE_DIR / "templates"

templates = Jinja2Templates(
    directory=str(TEMPLATES_DIR), context_processors=[add_csrf_token, add_permissions]
)
templates.env.globals["config"] = config
templates.env.globals["Action"] = Action
templates.env.globals["is_taken_over_cluster"] = is_taken_over_cluster
