# Hogares con acceso a internet (%)

Porcentaje de hogares con internet fija, móvil o satelital, sobre los hogares que respondieron al menos una de esas tres preguntas.
Sinónimos: conectividad, acceso a internet

```sql
SELECT round(100.0 * count(*) FILTER (WHERE 1 IN (p15d_serv_internet_fija, p15e_serv_internet_movil, p15f_serv_internet_satelital)) / nullif(count(*) FILTER (WHERE p15d_serv_internet_fija > 0 OR p15e_serv_internet_movil > 0 OR p15f_serv_internet_satelital > 0), 0), 1) FROM hogares WHERE tipo_operativo = 2
```
