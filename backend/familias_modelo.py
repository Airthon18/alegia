"""Componentes que comparten los modelos de LaLiga y de FootyStats."""
import math

from sklearn.ensemble import HistGradientBoostingClassifier

ELO_VENTAJA_LOCAL = 50


def esperado_elo(diferencia):
    return 1 / (1 + 10 ** (-(diferencia + ELO_VENTAJA_LOCAL) / 400))


def delta_elo(esperado, goles_local, goles_visitante):
    real = 1.0 if goles_local > goles_visitante else 0.5 if goles_local == goles_visitante else 0.0
    margen = abs(goles_local - goles_visitante)
    return 15 * (math.log(margen + 1) + 1 if margen else 1.0) * (real - esperado)


def clasificador():
    return HistGradientBoostingClassifier(
        max_iter=100, learning_rate=0.03, max_depth=2, min_samples_leaf=60,
        l2_regularization=10.0, early_stopping=False, random_state=42,
    )
