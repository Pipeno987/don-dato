# Tamaño medio del hogar

Personas en hogares particulares dividido por el número de hogares particulares.
Sinónimos: tamaño del hogar, personas por hogar

```sql
SELECT round(
  (SELECT count(*) FROM personas WHERE tipo_operativo = 2)::numeric
  / (SELECT count(*) FROM hogares WHERE tipo_operativo = 2), 1)
```
