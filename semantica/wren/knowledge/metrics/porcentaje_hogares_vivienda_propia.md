# Hogares en vivienda propia (%)

Porcentaje de hogares cuya vivienda es propia pagada o propia pagándose, sobre quienes respondieron.
Sinónimos: dueños de su vivienda, propietarios, tenencia propia

```sql
SELECT round(100.0 * count(*) FILTER (WHERE p12_tenencia_viv IN (1, 2)) / nullif(count(*) FILTER (WHERE p12_tenencia_viv > 0), 0), 1) FROM hogares WHERE tipo_operativo = 2
```
