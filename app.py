import math

def calcular_area_circulo(radio):
    """Calcula el area de un circulo dado su radio."""
    if radio < 0:
        raise ValueError("El radio no puede ser negativo")
    return math.pi * (radio ** 2)

def calcular_perimetro_circulo(radio):
    """Calcula el perimetro de un circulo dado su radio."""
    if radio < 0:
        raise ValueError("El radio no puede ser negativo")
    return 2 * math.pi * radio

def es_par(numero):
    """Verifica si un numero es par."""
    return numero % 2 == 0

if __name__ == "__main__":
    print("--- Calculadora Basica DevOps Quality Lab ---")
    r = 5
    print(f"El area de un circulo con radio {r} es: {calcular_area_circulo(r)}")
    print(f"El perimetro de un circulo con radio {r} es: {calcular_perimetro_circulo(r)}")
    print(f"El numero 10 es par?: {es_par(10)}")
