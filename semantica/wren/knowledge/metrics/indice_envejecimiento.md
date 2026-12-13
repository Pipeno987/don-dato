# Índice de envejecimiento

Personas de 65 años o más por cada 100 personas menores de 15 años.
Sinónimos: envejecimiento, adultos mayores por cada 100 niños

```sql
SELECT round(100.0 * count(*) FILTER (WHERE edad_quinquenal >= 65) / nullif(count(*) FILTER (WHERE edad_quinquenal < 15), 0), 1) FROM personas
```
