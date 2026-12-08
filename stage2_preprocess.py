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
    return cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=border)

def remove_stamps(bgr) -> np.ndarray:
    """Закрашивает цветные печати/штампы (синие, фиолетовые) inpaint'ом. Опционально."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)
    # печати = насыщенный цвет (не чёрный текст и не серый фон)
    mask = ((s > 60) & (v > 60) & ((h < 30) | (h > 100))).astype(np.uint8) * 255
    if mask.mean() < 0.5:   # цветного почти нет — не тратим время
        return bgr
    return cv2.inpaint(bgr, mask, 3, cv2.INPAINT_TELEA)

def preprocess(pil_img) -> tuple[np.ndarray, dict]:
    """Вход: PIL RGB-изображение. Выход: готовое для OCR изображение (BGR) + метрики."""
    bgr = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

    angle_before = estimate_skew(gray)
    bgr = deskew(bgr, angle_before)                      # 1) дескив
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    angle_after = estimate_skew(gray)

    den = cv2.fastNlMeansDenoising(gray, None, h=7,      # 2) шум
                                    templateWindowSize=7, searchWindowSize=21)
    # 3) контраст: CLAHE только если скан «вялый» — иначе не трогаем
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
    }
