# Hogares unipersonales (%)

Porcentaje de hogares formados por una sola persona.
Sinónimos: personas que viven solas, hogares de una persona

```sql
SELECT round(100.0 * count(*) FILTER (WHERE tipologia_hogar = 1) / nullif(count(*), 0), 1) FROM hogares WHERE tipo_operativo = 2
```
