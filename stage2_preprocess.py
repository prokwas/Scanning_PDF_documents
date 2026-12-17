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

def remove_stamps(bgr) -> tuple[np.ndarray, bool]:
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


def estimate_blueprint_noise(gray: np.ndarray, edge_threshold: float = 30.0) -> float:
    """
    Оценка шума фона (метод Иммеркера с маскированием границ по Собелю).
    Исключает линии чертежа, текст и ореолы JPEG-сжатия.
    """
    img_float = gray.astype(np.float32)

    # 1. Находим резкие границы через Собеля
    grad_x = cv2.Sobel(img_float, cv2.CV_32F, 1, 0, ksize=3)
    grad_y = cv2.Sobel(img_float, cv2.CV_32F, 0, 1, ksize=3)
    grad_mag = np.hypot(grad_x, grad_y)

    # 2. Маска границ + расширение 5x5 (убирает ореолы сжатия вокруг линий)
    edges = (grad_mag > edge_threshold).astype(np.uint8)
    edges_dilated = cv2.dilate(edges, np.ones((5, 5), np.uint8), iterations=1).astype(bool)

    # Маска чистого фона
    bg_mask = ~edges_dilated
    bg_mask[0, :] = bg_mask[-1, :] = bg_mask[:, 0] = bg_mask[:, -1] = False

    valid_pixels = int(np.sum(bg_mask))
    if valid_pixels < 1000:  # если чистого фона почти нет, безопаснее не трогать лист
        return 0.0

    # 3. Ядро Иммеркера только по пикселям чистого фона
    kernel_immerkaer = np.array(
        [[1, -2, 1],
         [-2, 4, -2],
         [1, -2, 1]], dtype=np.float32
    )
    convolved = cv2.filter2D(img_float, -1, kernel_immerkaer)

    sigma_sum = float(np.sum(np.abs(convolved[bg_mask])))
    sigma = sigma_sum * np.sqrt(0.5 * np.pi) / (6.0 * valid_pixels)
    return float(sigma)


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

    # 1) Дескив (убирание перекоса)
    # не крутим картинку зря, если перекос меньше 0.15 градуса (доли градуса). 
    # так как бикубическая интерполяция пересчитывает каждый пиксель -- возникает размывание линий толщиной 1–2 пикселя в ГОСТ-шрифте. 
    angle_before = estimate_skew(gray)
    if abs(angle_before) > 0.15:
        bgr = deskew(bgr, angle_before)
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        angle_after = estimate_skew(gray)
        deskewed = True
    else:
        angle_after = angle_before
        deskewed = False

    # 2) Шумоподавление: ТОЛЬКО если на фоне реально есть зерно/шум (sigma > 2.0)
    # На реальных сканах документов и чертежей noise_sigma почти всегда лежит в диапазоне 0.5 – 8.0
    noise_sigma = estimate_blueprint_noise(gray)
    if noise_sigma > 2.0:
        # Адаптивный порог яркости: покрывает ~3.5 сигмы шума,
        # но ограничен сверху значением 65, чтобы не размывать бледный текст
        sigma_color = float(np.clip(noise_sigma * 3.5, 25.0, 65.0))
        den = cv2.bilateralFilter(gray, d=5, sigmaColor=sigma_color, sigmaSpace=35)
        denoised = True
    else:
        den = gray
        sigma_color = None
        denoised = False

    # 3) Контраст: проверяем по 1-му и 90-му перцентилям (p1 ловит реальный цвет чернил!)
    # Если бумага серая (p90 < 220) или чернила бледные (p1 > 80) — мягко вытягиваем уровни
    p1, p90 = np.percentile(den, [1, 90])
    if p90 < 220 or p1 > 80:
        # Линейное растяжение уровней чище и безопаснее для OCR, чем CLAHE,
        # так как не создаёт локальных ореолов вокруг тонких букв
        den = np.clip((den.astype(np.float32) - p1) * (255.0 / max(p90 - p1, 1.0)), 0, 255).astype(np.uint8)
        contrast_adjusted = True
    else:
        contrast_adjusted = False

    out = cv2.cvtColor(den, cv2.COLOR_GRAY2BGR)     # отдаём grayscale в 3 каналах
    return out, {
        "stamps_removed": stamps_removed,
        "deskewed": deskewed,
        "skew_before_deg": round(float(angle_before), 4),
        "skew_after_deg": round(float(angle_after), 4),
        "noise_sigma": round(float(noise_sigma), 3),
        "denoised": denoised,
        "bilateral_sigma_color": round(float(sigma_color), 1) if sigma_color is not None else None,
        "contrast_adjusted": contrast_adjusted,
        "p1_p90": [round(float(p1), 1), round(float(p90), 1)],
    }


