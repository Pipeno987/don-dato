# Población afrodescendiente (%)

Porcentaje de personas que, por sus antepasados, tradiciones y cultura, son o se consideran afrodescendientes.

```sql
SELECT round(100.0 * count(*) FILTER (WHERE p29_afrodescendencia_rec = 1) / nullif(count(*) FILTER (WHERE p29_afrodescendencia_rec IN (1, 2)), 0), 1) FROM personas
```
