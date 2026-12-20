import os

VERSION = "2.1.39"
PRODUCT_NAME = "ФПВ Ухилянт"
# «Станція (розробка)» (tools/dev_station): main run from a clone, «<commit> <date>» in the environment.
DEV_STATION = os.environ.get("FPV_DEV_STATION", "")
WINDOW_TITLE = f"{PRODUCT_NAME} (розробка) {DEV_STATION}" if DEV_STATION else f"{PRODUCT_NAME} {VERSION}"
