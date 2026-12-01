"""
Módulo de evaluación de riesgo.
Combina el modelo de Machine Learning (ML), la heurística local de Zapopan,
la regla física y la detección de gases para determinar el nivel de riesgo.
"""

import json
import math
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import joblib
import pandas as pd

import config
from gasrise import NAMES, RiseDetector

# --- CONSTANTES ---
FEATURES = ["temp", "RH", "wind", "rain", "FFMC", "DMC", "DC", "ISI"]

# --- ESTADO GLOBAL ---
_modelo: dict[str, Any] = {"path": None, "obj": None}
_rise = RiseDetector()


def get_model() -> Optional[Any]:
    """Carga el modelo una vez y lo recarga solo si la ruta en config.json cambia."""
    path = config.get()["model"]["path"]
    if path != _modelo["path"]:
        _modelo["path"] = path
        try:
            _modelo["obj"] = joblib.load(path)
        except Exception as e:
            _modelo["obj"] = None
            print(f"Modelo no cargado: {e}")
    return _modelo["obj"]


def preload(db) -> None:
    """Reconstruye la línea base de gas desde la ventana reciente en SQLite.
    Se llama una vez al inicio para no perder el contexto tras un reinicio."""
    cfg = config.get()
    window = cfg["rise"]["window_min"] * 60
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=window)).isoformat(timespec="milliseconds")
    
    query = "SELECT ts, payload FROM readings WHERE ts >= ? ORDER BY id"
    rows = db.execute(query, (cutoff,)).fetchall()
    
    n = 0
    for ts, payload in rows:
        try:
            d = json.loads(payload)
            _rise.update(d.get("device", "dev"), d, datetime.fromisoformat(ts).timestamp(), cfg)
            n += 1
        except Exception:
            continue
    print(f"risk: preloaded {n} readings for the gas baseline", flush=True)


def calibrate_ml(prob_ml: Optional[float], p_local: float = 0.02, p_train: float = 0.564) -> Optional[float]:
    """
    Ajusta la probabilidad del modelo ML (entrenado en Argelia) a la realidad local.
    Utiliza la técnica de 'Prior Correction' mediante la función logit.
    """
    if prob_ml is None:
        return prob_ml
    
    # Evitar errores matemáticos si el modelo da 0% o 100% exactos
    prob_ml = max(0.001, min(0.999, prob_ml))
    
    logit = math.log(prob_ml / (1 - prob_ml))
    shift = math.log(p_local / (1 - p_local)) - math.log(p_train / (1 - p_train))
    return 1.0 / (1.0 + math.exp(-(logit + shift)))


def zapopan_climate_score(t: Optional[float], h: Optional[float]) -> float:
    """
    Calcula el riesgo ambiental local basado en la climatología de Zapopan.
    Retorna un valor entre 0.0 (seguro) y 1.0 (peligro extremo).
    """
    if t is None or h is None:
        return 0.0
    
    # Temperatura: 20°C (0.0) a 40°C (1.0)
    t_score = max(0.0, min(1.0, (t - 20.0) / 20.0))
    
    # Humedad: 80% (0.0) a 10% (1.0)
    h_score = max(0.0, min(1.0, (80.0 - h) / 70.0))
    
    # Compuerta AND: Debe hacer calor Y estar seco
    return t_score * h_score


def nivel(r: Optional[float], levels: dict) -> str:
    """Mapea el score a los 3 niveles de la web, priorizando la seguridad."""
    if r is None:
        return "SIN_DATOS"
    if r >= 0.85:       # Solo regla física extrema o gas (1.0)
        return "CRITICO"
    if r >= 0.30:
        return "PRECAUCION"
    return "NORMAL"


def evaluar(d: dict, now: Optional[float] = None) -> dict:
    """Evalúa una lectura de sensores y retorna el dict con el nivel de riesgo."""
    cfg = config.get()
    t, h = d.get("temperature"), d.get("humidity")
    prob, razon = None, "Sin datos ambientales"

    # --- 1. Riesgo Ambiental (Regla Física + ML + Zapopan) ---
    if t is not None and h is not None:
        rule = cfg["physical_rule"]
        modelo = get_model()

        if t >= rule["temp_min"] and h <= rule["rh_max"]:
            prob, razon = rule["risk"], "Regla fisica: calor extremo y sequia"
        else:
            # Inferencia del modelo ML
            prob_ml = 0.0
            if modelo is not None:
                X = pd.DataFrame([{"temp": t, "RH": h, **cfg["model"]["defaults"]}])[FEATURES]
                raw_prob = float(modelo.predict_proba(X)[0][1])
                prob_ml = calibrate_ml(raw_prob)

            # Inferencia del score local
            prob_local = zapopan_climate_score(t, h)

            # Tomar el escenario más pesimista (contexto + realidad local)
            prob = max(prob_ml, prob_local)
            razon = f"Clima local Zapopan ({prob_local*100:.0f}%) + ML ({prob_ml*100:.0f}%)"

    # --- 2. Detección de Alzas de Gas (gasrise) ---
    rises, bases = [], {}
    if cfg["rise"]["enabled"]:
        try:
            rises, bases = _rise.update(d.get("device", "dev"), d, now or time.time(), cfg)
        except Exception as e:
            print(f"rise check failed: {e}", flush=True)

    # --- 3. Umbrales Absolutos de Gas ---
    motivos = []
    if d.get("warm", 1):  # Ignorar gases durante el calentamiento
        th = cfg["gas_thresholds"]
        
        if (d.get("mq2") or 0) > th["mq2"]:
            motivos.append("Humo (MQ-2)")
        if (d.get("mq135") or 0) > th["mq135"]:
            motivos.append("CO2/VOC (MQ-135)")
        if (d.get("mq7") or 0) > th["mq7"]:
            motivos.append("CO (MQ-7)")
            
        for s, v, base in rises:
            if NAMES[s] not in motivos:
                motivos.append(f"Alza rapida {NAMES[s]} x{v / base:.1f}")

    # --- 4. Fusión y Decisión Final ---
    if motivos:
        riesgo, razon = 1.0, f"Sensor de gas: {', '.join(motivos)}"
    else:
        riesgo = prob

    # Construir payload de salida
    out = {
        "risk_env": None if prob is None else round(prob, 3),
        "risk": None if riesgo is None else round(riesgo, 3),
        "risk_level": nivel(riesgo, cfg["levels"]),
        "risk_reason": razon,
        "gas_alert": bool(motivos)
    }
    
    if bases:
        out["gas_base"] = bases

    return out