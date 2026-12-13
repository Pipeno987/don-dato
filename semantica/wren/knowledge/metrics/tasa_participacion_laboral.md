# Tasa de participación laboral

Porcentaje de personas de 15 años o más que están ocupadas o desocupadas (fuerza de trabajo), sobre quienes tienen situación declarada.
Sinónimos: participación en el mercado laboral, fuerza de trabajo

```sql
SELECT round(100.0 * count(*) FILTER (WHERE sit_fuerza_trabajo IN (1, 2)) / nullif(count(*) FILTER (WHERE sit_fuerza_trabajo IN (1, 2, 3)), 0), 1) FROM personas
```
