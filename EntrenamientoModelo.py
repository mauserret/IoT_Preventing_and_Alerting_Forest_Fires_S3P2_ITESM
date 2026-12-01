"""
Script de entrenamiento para el modelo de riesgo de incendios forestales.
Migra del dataset de Portugal al de Argelia (etiqueta binaria real).
Implementa validación cruzada, comparación contra baseline y guardado del modelo.
"""

import sys
import joblib
import numpy as np
import pandas as pd
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import cross_val_score, StratifiedKFold

# --- CONSTANTES ---
DATASET_PATH = "Algerian_forest_fires_dataset_CLEANED.csv"
MODEL_OUTPUT_PATH = "modelo_rf_fuerte.pkl"
RANDOM_STATE = 42
CV_SPLITS = 5
COLUMNAS_NUMERICAS = ["Temperature", "RH", "Ws", "Rain", "FFMC", "DMC", "DC", "ISI"]


def cargar_y_limpiar_datos(filepath):
    """Carga el CSV, limpia los datos sucios de Kaggle y retorna X, y."""
    try:
        df = pd.read_csv(filepath)
    except FileNotFoundError:
        print(f"Error: No se encontró el archivo '{filepath}'.")
        print("Descárgalo de Kaggle y ponlo en esta carpeta.")
        sys.exit(1)

    # Limpieza profunda
    df.columns = df.columns.str.strip()
    
    for col in COLUMNAS_NUMERICAS:
        df[col] = pd.to_numeric(df[col], errors='coerce')

    # Filtrar solo filas válidas
    df["Classes"] = df["Classes"].astype(str).str.strip().str.lower()
    df = df[df["Classes"].isin(["fire", "not fire"])]
    df = df.dropna(subset=COLUMNAS_NUMERICAS + ["Classes"])

    print(f"Total de filas válidas después de limpieza: {len(df)}")

    # Crear variable objetivo y renombrar columnas
    df["incendio"] = (df["Classes"] == "fire").astype(int)
    df = df.rename(columns={"Temperature": "temp", "Ws": "wind", "Rain": "rain"})

    features = ["temp", "RH", "wind", "rain", "FFMC", "DMC", "DC", "ISI"]
    return df[features], df["incendio"]


def entrenar_y_evaluar(X, y):
    """Entrena el Random Forest, evalúa con validación cruzada y retorna el modelo."""
    rf = RandomForestClassifier(
        n_estimators=100, 
        max_depth=10, 
        random_state=RANDOM_STATE, 
        class_weight='balanced'
    )
    
    cv = StratifiedKFold(n_splits=CV_SPLITS, shuffle=True, random_state=RANDOM_STATE)

    # 1. Evaluación del Baseline (Dummy)
    dummy = DummyClassifier(strategy="most_frequent")
    scores_dummy = cross_val_score(dummy, X, y, cv=cv, scoring='roc_auc')

    # 2. Evaluación del Modelo Real
    scores_auc = cross_val_score(rf, X, y, cv=cv, scoring='roc_auc')
    scores_acc = cross_val_score(rf, X, y, cv=cv, scoring='accuracy')

    print("\n--- Comparación con Baseline (Dummy) ---")
    print(f"Dummy ROC-AUC:  {np.mean(scores_dummy):.2f}")
    print(f"Modelo ROC-AUC: {np.mean(scores_auc):.2f}")

    print(f"\n--- Resultados de Validación Cruzada ({CV_SPLITS} pliegues) ---")
    print(f"Precisión (Accuracy) promedio: {np.mean(scores_acc):.2f}")
    print(f"ROC-AUC promedio:              {np.mean(scores_auc):.2f}")

    # 3. Entrenar modelo final con TODOS los datos
    rf.fit(X, y)
    return rf


def main():
    """Función principal que orquesta el pipeline."""
    print("Iniciando entrenamiento del modelo...")
    X, y = cargar_y_limpiar_datos(DATASET_PATH)
    
    modelo = entrenar_y_evaluar(X, y)

    # Calcular la tasa base para la calibración en risk.py
    tasa_base = y.mean()
    print(f"\n>>> TASA BASE DE ARGELIA (p_train): {tasa_base:.3f}")
    print(">>> Anota este número para actualizar calibrate_ml en risk.py <<<\n")

    # Guardar el modelo
    joblib.dump(modelo, MODEL_OUTPUT_PATH)
    print(f"Modelo guardado con éxito en '{MODEL_OUTPUT_PATH}'.")


if __name__ == "__main__":
    main()