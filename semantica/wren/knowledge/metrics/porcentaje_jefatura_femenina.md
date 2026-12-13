# Hogares con jefatura femenina (%)

Porcentaje de hogares particulares cuya jefa de hogar es mujer.
Sinónimos: jefas de hogar, hogares encabezados por mujeres

```sql
SELECT round(100.0 * count(*) FILTER (WHERE sexo = 2) / nullif(count(*), 0), 1) FROM personas WHERE parentesco = 1 AND tipo_operativo = 2
```
