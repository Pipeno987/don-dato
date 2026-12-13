# Hogares en vivienda arrendada (%)

Porcentaje de hogares que arriendan su vivienda (con o sin contrato), sobre quienes respondieron.
Sinónimos: arrendatarios, arriendan

```sql
SELECT round(100.0 * count(*) FILTER (WHERE p12_tenencia_viv IN (3, 4)) / nullif(count(*) FILTER (WHERE p12_tenencia_viv > 0), 0), 1) FROM hogares WHERE tipo_operativo = 2
```
