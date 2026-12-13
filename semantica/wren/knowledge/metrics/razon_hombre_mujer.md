# Razón hombre-mujer

Hombres por cada 100 mujeres.
Sinónimos: índice de masculinidad, relación hombres mujeres

```sql
SELECT round(100.0 * count(*) FILTER (WHERE sexo = 1) / nullif(count(*) FILTER (WHERE sexo = 2), 0), 1) FROM personas
```
