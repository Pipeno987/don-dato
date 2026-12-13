# Tasa de alfabetización (15 años o más)

Porcentaje de personas de 15 años o más que saben leer y escribir, sobre quienes respondieron.
Sinónimos: alfabetismo, saben leer y escribir

```sql
SELECT round(100.0 * count(*) FILTER (WHERE p37_alfabet = 1) / nullif(count(*) FILTER (WHERE p37_alfabet IN (1, 2)), 0), 1) FROM personas WHERE edad_quinquenal >= 15
```
