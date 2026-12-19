"""Variables causales de partidos cerrados, calculadas por competición."""
from collections import defaultdict, deque

import numpy as np
import footystats
from familias_modelo import delta_elo, esperado_elo

ESTADISTICAS = (("hx", "ax"), ("hc", "ac"), ("hyk", "ayk"), ("hrk", "ark"),
                ("hs", "as"), ("hq", "aq"), ("hp", "ap"), ("h1", "a1"), ("hk", "ak"))
VENTANAS = (5, 10, 20)


def media(valores):
    valores = [v for v in valores if v is not None and np.isfinite(v)]
    return float(np.mean(valores)) if valores else np.nan


class HistorialEquipos:
    def __init__(self):
        self.equipos = defaultdict(lambda: deque(maxlen=20))
        self.casa = defaultdict(lambda: deque(maxlen=10))
        self.fuera = defaultdict(lambda: deque(maxlen=10))
        self.directos = defaultdict(lambda: deque(maxlen=5))
        self.elo = defaultdict(lambda: 1500.0)
        self.tabla = defaultdict(dict)
        self.racha = defaultdict(int)

    def incorporar(self, p):
        h, a, gh, ga = p["h"], p["a"], p["hg"], p["ag"]
        rh, ra = self.elo[h], self.elo[a]
        d = delta_elo(esperado_elo(rh - ra), gh, ga)
        self.elo.update({h: rh + d, a: ra - d})
        tabla = self.tabla[p.get("sid")]
        for lado, rival, gf, gc, elo, indice, sede in (
            (h, a, gh, ga, ra, 0, self.casa), (a, h, ga, gh, rh, 1, self.fuera),
        ):
            puntos = 3 if gf > gc else int(gf == gc)
            primer = p.get(("h1", "a1")[indice])
            segundo = gf - primer if primer is not None and gf >= primer else None
            medidas = [p.get(par[indice]) for par in ESTADISTICAS[:-1]]
            medidas.append(footystats.tarjetas_disponibles(p)[indice])
            fila = (gf, gc, puntos, elo, segundo, *medidas, p["t"], p.get(("ax", "hx")[indice]))
            self.equipos[lado].append(fila)
            sede[lado].append(fila)
            self.directos[lado, rival].append((gf, gc, puntos))
            self.racha[lado] = (max(0, self.racha[lado]) + 1 if gf > gc else
                                min(0, self.racha[lado]) - 1 if gf < gc else 0)
            pt, dg, goles = tabla.get(lado, (0, 0, 0))
            tabla[lado] = pt + puntos, dg + gf - gc, goles + gf

    def vector(self, p):
        h, a = p["h"], p["a"]
        tabla = self.tabla.get(p.get("sid"), {})
        vector = [self.elo.get(h, 1500) - self.elo.get(a, 1500)]
        for lado, otro, sede in ((h, a, self.casa), (a, h, self.fuera)):
            juegos = list(self.equipos.get(lado, ()))
            vector.extend([self.racha.get(lado, 0), (p["t"] - juegos[-1][-2]) / 86400 if juegos else np.nan,
                           1 + sum(v > tabla[lado] for v in tabla.values()) if lado in tabla else np.nan])
            for n in VENTANAS:
                ultimos = juegos[-n:]
                vector.extend(media(f[i] for f in ultimos) for i in (*range(5 + len(ESTADISTICAS)), -1))
            vector.extend(media(f[i] for f in sede.get(lado, ())) for i in range(5))
            vector.extend(media(f[i] for f in self.directos.get((lado, otro), ())) for i in range(3))
        return vector


def construir(hist):
    estado = HistorialEquipos()
    filas = hist.filas
    cursor = 0
    rasgos = []
    for p in filas:
        while filas[cursor]["t"] < p["t"] - footystats.MARGEN_PARTIDO_S:
            estado.incorporar(filas[cursor])
            cursor += 1
        rasgos.append(estado.vector(p))
    return np.asarray(rasgos, dtype=float)


def para_partido(filas, partido):
    estado = HistorialEquipos()
    for p in filas:
        if p["t"] < partido["t"] - footystats.MARGEN_PARTIDO_S:
            estado.incorporar(p)
    return np.asarray([estado.vector(partido)], dtype=float)
