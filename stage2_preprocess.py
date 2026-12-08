import cv2
import numpy as np

def estimate_skew(gray, min_len_frac=0.5, max_abs_angle=10.0) -> float:
    """Оценка скоса по длинным горизонтальным линиям (линии таблиц, рамки чертежа)."""
    edges = cv2.Canny(gray, 50, 150)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 720, threshold=150,
                            minLineLength=int(gray.shape[1] * min_len_frac), maxLineGap=15)
    angles = []
    if lines is not None:
        for x1, y1, x2, y2 in lines.reshape(-1, 4):
            a = np.degrees(np.arctan2(y2 - y1, x2 - x1))
            if abs(a) > 45:                     # линия «почти вертикальная» — сводим к горизонтальной
                a += -90 if a > 0 else 90
            if abs(a) < max_abs_angle:          # доверяем только малым углам
                angles.append(a)
    return float(np.median(angles)) if angles else 0.0

def deskew(img, angle) -> np.ndarray:
    h, w = img.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    border = (255, 255, 255) if img.ndim == 3 else 255
    return cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT, borderValue=border)

def remove_stamps(bgr) -> np.ndarray:
    """
    Закрашивает цветные печати/штампы (синие, фиолетовые) inpaint'ом. Опционально.
    
    s > 60 — цвет насыщенный. Отсекает чёрный текст (S≈0), серый фон, карандаш.
    v > 60 — не слишком тёмный. Отсекает тёмные цвета, к которым близок текст, и тени.
    h < 30 | h > 100 — оттенок из «красно-оранжевой» зоны или из «сине-фиолетовой». 
    Типовые чернила печатей — синие (h ≈ 110–130) и фиолетовые (h ≈ 130–160) попадают во вторую ветку,
    красные штампы («оплачено», даты) — в первую.
    """
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)
    # печати = насыщенный цвет S высокая.
    mask = ((s > 60) & (v > 60) & ((h < 30) | (h > 100))).astype(np.uint8) * 255
    if mask.mean() / 255 < 0.005:    # цветных пикселей меньше 0,5% — выходим
        return bgr, False
    return cv2.inpaint(bgr, mask, 3, cv2.INPAINT_TELEA), True

def preprocess(pil_img) -> tuple[np.ndarray, dict]:
    """
    Вход: PIL RGB-изображение. 
    Выход: готовое для OCR изображение (BGR) + метрики.
    """
    # перевод в BGR формат 
    bgr = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)

    # 0) Удаляем печати/штампы — пока картинка цветная
    bgr, stamps_removed = remove_stamps(bgr)                         

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

    # 1) дескив - убирание перекоса
    angle_before = estimate_skew(gray)
    bgr = deskew(bgr, angle_before)                     
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    angle_after = estimate_skew(gray) # должен быть близок к нулю

    # 2) Убирает шум «нелокальными средними»
    den = cv2.fastNlMeansDenoising(gray, None, h=7, templateWindowSize=7, searchWindowSize=21)

    # 3) контраст: CLAHE только если скан «вялый» (бледный, серый скан — слабый контраст между текстом и бумагой) — иначе не трогаем
    p5, p95 = np.percentile(den, [5, 95])
    if p95 - p5 < 200:                                   # малый динамический диапазон
        den = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(den)
        clahe_used = True
    else:
        clahe_used = False

    out = cv2.cvtColor(den, cv2.COLOR_GRAY2BGR)          # отдаём grayscale в 3 каналах
    return out, {
        "skew_before_deg": angle_before,
        "skew_after_deg": angle_after,
        "clahe_used": clahe_used,
        "p5_p95": (float(p5), float(p95)),
        "stamps_removed": stamps_removed
    }


