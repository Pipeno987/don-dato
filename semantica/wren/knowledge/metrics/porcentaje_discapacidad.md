# Población con discapacidad (%)

Porcentaje de personas de 5 años o más con discapacidad (Washington Group), sobre quienes respondieron.
Sinónimos: personas con discapacidad, dificultades funcionales

```sql
SELECT round(100.0 * count(*) FILTER (WHERE discapacidad = 1) / nullif(count(*) FILTER (WHERE discapacidad IN (1, 2)), 0), 1) FROM personas
```
