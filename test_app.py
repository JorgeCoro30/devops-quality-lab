import math
import pytest
from app import calcular_area_circulo, calcular_perimetro_circulo, es_par


def test_calcular_area_circulo_valido():
    assert math.isclose(calcular_area_circulo(5), math.pi * 25)
    assert calcular_area_circulo(0) == 0.0


def test_calcular_area_circulo_negativo():
    with pytest.raises(ValueError, match="negativo"):
        calcular_area_circulo(-1)


def test_calcular_perimetro_circulo_valido():
    assert math.isclose(calcular_perimetro_circulo(5), 2 * math.pi * 5)
    assert calcular_perimetro_circulo(0) == 0.0


def test_calcular_perimetro_circulo_negativo():
    with pytest.raises(ValueError, match="negativo"):
        calcular_perimetro_circulo(-3)


def test_es_par():
    assert es_par(10) is True
    assert es_par(7) is False
    assert es_par(0) is True
    assert es_par(-4) is True
