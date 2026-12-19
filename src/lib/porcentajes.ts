// Reparte 100 % entre las probabilidades (en décimas) para que el total sea exactamente 100,0 %.
export const porcentajesQueSuman100 = (probs: number[]): number[] => {
  const total = probs.reduce((a, b) => a + b, 0) || 1;
  const exactos = probs.map((p) => (p / total) * 1000);
  const base = exactos.map(Math.floor);
  let resto = 1000 - base.reduce((a, b) => a + b, 0);
  exactos
    .map((x, i) => ({ i, frac: x - Math.floor(x) }))
    .sort((a, b) => b.frac - a.frac)
    .forEach(({ i }) => {
      if (resto-- > 0) base[i] += 1;
    });
  return base.map((d) => d / 10);
};
