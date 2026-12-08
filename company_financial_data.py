import math
def safe_number(value):
    try:
        result=float(str(value).replace(",", ""))
        return result if math.isfinite(result) else None
    except (ValueError,TypeError):
        return None
