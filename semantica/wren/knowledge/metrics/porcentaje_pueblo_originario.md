# Población perteneciente a pueblos originarios (%)

Porcentaje de personas que son o se consideran pertenecientes a un pueblo indígena u originario.
Sinónimos: indígenas, pueblos indígenas, mapuche (ver p28_pueblo_pert)

```sql
SELECT round(100.0 * count(*) FILTER (WHERE p28_autoid_pueblo = 1) / nullif(count(*) FILTER (WHERE p28_autoid_pueblo IN (1, 2)), 0), 1) FROM personas
```
