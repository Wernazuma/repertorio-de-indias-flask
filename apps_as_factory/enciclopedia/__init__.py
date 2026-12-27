# enciclopedia/__init__.py
from flask import Blueprint

# Name "enciclopedia" ist der Blueprint-Name
bp = Blueprint(
    "enciclopedia",
    __name__,
    template_folder="templates",
    static_folder="static",
)

# die Routen in routes.py registrieren
from . import routes  # noqa: F401
from . import shapes  # noqa: F401  (territory polygons as GeoJSON)
from . import mapmaker  # noqa: F401  (data for the map tab of the territories)
from . import discussion  # noqa: F401  (public log of suggestions and comments)
from . import suggestions  # noqa: F401  (user-contributed suggestion + admin routes)
