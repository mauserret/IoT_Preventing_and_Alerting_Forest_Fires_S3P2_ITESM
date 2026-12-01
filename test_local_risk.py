"""
Script de pruebas locales para el módulo de evaluación de riesgo.
Imprime el resultado de distintos escenarios climáticos y de gas.
"""

from typing import Any, Dict
import risk


def imprimir_resultado(id_escenario: int, nombre: str, datos: Dict[str, Any]) -> None:
    """Ejecuta un escenario y formatea la salida por consola."""
    res = risk.evaluar(datos)
    
    # Formateo visual limpio
    print(f"[{id_escenario}] {nombre}")
    print(f"    Datos:  Temp: {datos['temperature']}°C | RH: {datos['humidity']}% | MQ-2: {datos['mq2']}")
    print(f"    Nivel:  {res.get('risk_level', 'ERROR')} (Riesgo: {res.get('risk', 'N/A')})")
    print(f"    Razón:  {res.get('risk_reason', 'N/A')}")
    print("-" * 60)


def main() -> None:
    """Ejecuta la batería de escenarios."""
    print("\n=== TESTING ZAPOPAN CLIMATE SCORE & RISK LOGIC ===\n")

    # Escenario 1: Día normal (22°C, 70% HR, gases bajos)
    d1 = {"temperature": 22.0, "humidity": 70.0, "mq2": 200, "mq135": 300, "mq7": 1000, "warm": 1}
    imprimir_resultado(1, "Día Normal", d1)

    # Escenario 2: Calor y sequía (34°C, 20% HR)
    d2 = {"temperature": 34.0, "humidity": 20.0, "mq2": 200, "mq135": 300, "mq7": 1000, "warm": 1}
    imprimir_resultado(2, "Calor y Sequía", d2)

    # Escenario 3: Calor extremo (38°C, 15% HR) - Dispara regla física
    d3 = {"temperature": 38.0, "humidity": 15.0, "mq2": 200, "mq135": 300, "mq7": 1000, "warm": 1}
    imprimir_resultado(3, "Calor Extremo", d3)

    # Escenario 4: Humo detectado (MQ-2 > 1500) - Anula el clima
    d4 = {"temperature": 22.0, "humidity": 70.0, "mq2": 1600, "mq135": 300, "mq7": 1000, "warm": 1}
    imprimir_resultado(4, "Humo Detectado", d4)


if __name__ == "__main__":
    main()