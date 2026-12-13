# Población inmigrante internacional (%)

Porcentaje de personas nacidas fuera de Chile, sobre quienes declararon lugar de nacimiento.
Sinónimos: extranjeros, migrantes, nacidos en el extranjero

```sql
SELECT round(100.0 * count(*) FILTER (WHERE p25_lug_nacimiento_rec = 2) / nullif(count(*) FILTER (WHERE p25_lug_nacimiento_rec IN (1, 2)), 0), 1) FROM personas
```
