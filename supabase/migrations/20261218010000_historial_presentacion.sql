-- Keep raw generated narratives behind the verified server route.
revoke select on public.predicciones from authenticated;
grant select (id, user_id, created_at, origen, consulta, equipo_local, equipo_visitante,
              prob_local, prob_empate, prob_visitante, marcador_probable,
              goles_esperados_local, goles_esperados_visitante, ambos_marcan, over_2_5)
on public.predicciones to authenticated;
