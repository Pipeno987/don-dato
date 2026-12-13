# Viviendas censadas

Viviendas particulares y colectivas (excluye los registros del operativo calle).

```sql
SELECT count(*) FROM viviendas WHERE tipo_operativo IN (2, 3)
```
