# Reglas del censo 2024

- **codigos_especiales**: -99: No respuesta. Se excluye del denominador de los porcentajes ("con información").; -66: Valor suprimido por anonimización (control de divulgación del INE).; NULL: No aplica (la pregunta no corresponde a esa persona, hogar o vivienda).
- **variables_de_cantidad**: En edad, escolaridad, cant_per, cant_hog, p11a_num_personas, p11c_num_hogar, número de hijos (p46*, p47*) y p48_anio_nac_uh, los códigos -99 y -66 se cargaron como NULL; AVG y SUM los excluyen solos. En las variables categóricas -99/-66 se conservan como código.
- **edad**: `edad` viene truncada en 85 ("85 o más") y anonimizada (-66 → NULL) en 151.199 personas. Para tramos de edad usar `edad_quinquenal` (0, 5, …, 85 = límite inferior del tramo), que no tiene valores suprimidos.
- **porcentajes**: Los porcentajes del INE se calculan sobre los casos con información (excluyen -99 y no aplica), salvo que la métrica diga otra cosa.
- **territorio**: region, provincia y comuna son códigos; los nombres están en censo.regiones, censo.provincias y censo.comunas. Lugar de nacimiento, residencia anterior, nacionalidad y lugar de trabajo (*_esp) usan censo.territorios_especificos.

## Conceptos

- **vivienda_particular**: Vivienda destinada al alojamiento de uno o más hogares (casa, departamento, pieza, mediagua, etc.). SQL: `viviendas.tipo_operativo = 2`
- **vivienda_colectiva**: Vivienda de uso colectivo (hospitales, cárceles, residenciales, internados, etc.). Sus personas no forman hogares particulares. SQL: `tipo_operativo = 3`
- **operativo_calle**: Personas en situación de calle, censadas en un operativo especial. Cada una figura como una "vivienda" y un "hogar" en la base. SQL: `tipo_operativo = 1`
- **vivienda_censada**: Viviendas particulares y colectivas (excluye los registros del operativo calle). SQL: `viviendas.tipo_operativo IN (2, 3)`
- **hogar**: Persona o grupo de personas que residen en una vivienda particular y comparten un presupuesto de alimentación. Las cifras oficiales de hogares consideran solo viviendas particulares. SQL: `hogares.tipo_operativo = 2` OJO: censo.hogares tiene 6.622.597 filas, pero los hogares censados son 6.596.527: la tabla incluye un registro por vivienda colectiva (4.320) y por persona en situación de calle (21.750).
- **jefe_de_hogar**: Persona reconocida como jefa o jefe por los demás miembros del hogar. SQL: `personas.parentesco = 1`
- **vivienda_ocupada_con_moradores_presentes**: Vivienda particular con personas presentes al momento del censo; universo de las preguntas de materialidad, servicios y hacinamiento. SQL: `viviendas.p3b_estado_ocupacion = 1`
- **area**: Área urbana (1) o rural (2) según la clasificación censal del INE. SQL: `area IN (1, 2)`
- **inmigrante_internacional**: Persona nacida fuera de Chile. SQL: `personas.p25_lug_nacimiento_rec = 2`
- **pueblo_originario**: Persona que es o se considera perteneciente a algún pueblo indígena u originario. SQL: `personas.p28_autoid_pueblo = 1`
- **discapacidad**: Persona de 5 años o más que declara mucha dificultad o no poder realizar al menos una de las seis actividades básicas del Washington Group (ver, oír, caminar, recordar, cuidado personal, comunicarse). SQL: `personas.discapacidad = 1`
- **hacinamiento**: Medio: 2,5 a menos de 5 personas por dormitorio. Crítico: 5 o más personas por dormitorio, o sin dormitorios. Definición del Minvu para el déficit habitacional (Síntesis, p. 72). SQL: `viviendas.indice_hacinamiento IN (2, 3)`
- **poblacion_economicamente_activa**: Personas de 15 años o más ocupadas o desocupadas. SQL: `personas.sit_fuerza_trabajo IN (1, 2)`
