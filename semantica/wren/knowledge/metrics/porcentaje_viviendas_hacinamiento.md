# Viviendas con hacinamiento (%)

Porcentaje de viviendas particulares ocupadas con hacinamiento medio o crítico, sobre las que tienen información de dormitorios.
Sinónimos: hacinamiento, viviendas hacinadas

```sql
SELECT round(100.0 * count(*) FILTER (WHERE indice_hacinamiento IN (2, 3)) / nullif(count(*) FILTER (WHERE indice_hacinamiento IN (1, 2, 3)), 0), 1) FROM viviendas
```
