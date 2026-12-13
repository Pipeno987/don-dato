# Hogares con internet fija (%)

Porcentaje de hogares con internet fija, sobre quienes respondieron esa pregunta.

```sql
SELECT round(100.0 * count(*) FILTER (WHERE p15d_serv_internet_fija = 1) / nullif(count(*) FILTER (WHERE p15d_serv_internet_fija > 0), 0), 1) FROM hogares WHERE tipo_operativo = 2
```
