import math

def calcular_area_circulo(radio):
    """Calcula el área de un círculo dado su radio."""
    if radio < 0:
        raise ValueError("El radio no puede ser negativo")
    return math.pi * (radio ** 2)

def es_par(numero):
    """Verifica si un número es par."""
    return numero % 2 == 0

if __name__ == "__main__":
    print("--- Calculadora Básica DevOps Quality Lab ---")
    r = 5
    print(f"El área de un círculo con radio {r} es: {calcular_area_circulo(r)}")
    print(f"¿El número 10 es par?: {es_par(10)}")