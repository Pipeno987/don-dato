# Años de escolaridad promedio (18 años o más)

Promedio de años de estudio aprobados de las personas de 18 años o más.
Sinónimos: escolaridad, años de estudio, nivel educativo promedio

```sql
SELECT round(avg(escolaridad), 1) FROM personas WHERE edad >= 18
```
