# Thesaurus migration report

Output: `D:\Documents\GitHub\repertorio-de-indias-flask\apps_as_factory\data\tesauro.xml`. Re-generate with `py -3.9 transform/tesauro_html_to_xml.py --force`.

## General

- (nothing)

## Stubs (no text yet): 55

`dubleta`, `plaza`, `presidio`, `real_de_minas`, `asiento`, `asiento_de_minas`, `sitio`, `puesto`, `mineral`, `playa`, `valle`, `congregacion`, `fortin`, `vigia`, `castillo`, `pueblo_de_indios`, `pueblo_de_libres`, `rancheria`, `demonimo`, `palenque`, `parroquia`, `barrio`, `villa_imperial`, `posta`, `tambo`, `convento`, `hospital`, `ingenio`, `molino`, `obraje`, `paraje`, `puente`, `puerto`, `trapiche`, `arruinado`, `hacienda`, `estancia`, `rancho`, `pago`, `hato`, `parcialidad`, `republica`, `cuartel`, `institucion`, `tipos_de_asentamientos`, `orden_religiosa`, `SJ`, `Secular`, `OP`, `OSA`, `OdeMerc`, `OFM`, `OFMCap`, `iglesia_cat`, `OFMRec`

## Per concept

### sagrario
- broader `entidades_religiosas` is not a known ID; ignored
- CANDIDATE for the database section (box): ""Sagrario" se usa en listas de curatos y parroquias para referirse al …"

### santuario
- broader `entidades_religiosas` is not a known ID; ignored
- CANDIDATE for the database section (box): "Lugar sagrado, destino de peregrinaciones y centro de actividades reli…"

### viceparroquia
- broader `entidades_religiosas` is not a known ID; ignored

### agregado
- page title "Distrito agregado" differs from the label "Agregado"; kept as altLabel
- unresolved link `agregado-lista` kept as `<ref missing>` (renders as plain text)
- CANDIDATE for the database section (box): "En algunos contextos era frecuente la agregación de dos jurisdicciones…"

### alcaldia_mayor
- unresolved link `alcaldia_mayor-lista` kept as `<ref missing>` (renders as plain text)
- unresolved link `justicia_mayor` kept as `<ref missing>` (renders as plain text)
- CANDIDATE for the database section (box): "La alcaldía mayor (AM), junto con el corregimiento y la gobernación, e…"
- CANDIDATE for the database section (box): "En la base de datos, las alcaldías mayores que muchas veces aparecen s…"

### arzobispado
- unresolved link `arzobispado-lista` kept as `<ref missing>` (renders as plain text)

### audiencia
- unresolved link `audiencia-lista` kept as `<ref missing>` (renders as plain text)

### base_de_datos
- page title "La base de datos" differs from the label "Base de datos"; kept as altLabel
- unresolved link `tablas_database` kept as `<ref missing>` (renders as plain text) (×2)
- unresolved link `WebGIS` kept as `<ref missing>` (renders as plain text) (×4)
- image `hgis/db.jpeg` kept as <graphic>, but the file is missing
- image `hgis/pueblos_wip_0.jpeg` kept as <graphic>, but the file is missing
- unresolved link `servicio-poblaciones` kept as `<ref missing>` (renders as plain text)
- unresolved link `servicio-territorios` kept as `<ref missing>` (renders as plain text) (×2)
- unresolved link `servicio-fronteras` kept as `<ref missing>` (renders as plain text)
- image `hgis/entidades_0.jpeg` kept as <graphic>, but the file is missing
- image `hgis/lcgacapulco.jpeg` kept as <graphic>, but the file is missing
- unresolved link `servicio-datos-agregados` kept as `<ref missing>` (renders as plain text)
- unresolved link `tabla_fuentes` kept as `<ref missing>` (renders as plain text)

### cabecera
- page title "Distrito cabecera" differs from the label "Cabecera"; kept as altLabel
- unresolved link `cabecera-lista` kept as `<ref missing>` (renders as plain text)

### cabildo
- CANDIDATE for the database section (box): "En el ámbito de la república de españoles, el cabildo era una expresió…"

### capitania_general
- unresolved link `capitania_general-lista` kept as `<ref missing>` (renders as plain text)

### ciudad
- CANDIDATE for the database section (box): "En nuestra base de datos, este tipo de ciudades lo incluímos en la cat…"
- CANDIDATE for the database section (box): "Generalmente, en la base de datos la ciudad trasladada con sus coorden…"

### comandancia_general
- unresolved link `comandancia_general-lista` kept as `<ref missing>` (renders as plain text)

### concepto_lcg
- page title "El concepto LCG" differs from the label "Concepto lcg"; kept as altLabel
- image `hgis/lcgzaragoza.jpg` kept as <graphic>, but the file is missing
- image `hgis/zaragoza0148.jpg` kept as <graphic>, but the file is missing
- image `hgis/zaragoza4908.jpg` kept as <graphic>, but the file is missing
- image `hgis/zaragoza01-08.jpg` kept as <graphic>, but the file is missing
- horizontal rule <hr> dropped

### corregimiento
- unresolved link `corregimiento-lista` kept as `<ref missing>` (renders as plain text)

### dos_republicas
- page title "Las dos repúblicas" differs from the label "Dos repúblicas"; kept as altLabel

### entidades_administrativas
- unresolved link `tabla_entidades` kept as `<ref missing>` (renders as plain text)
- unresolved link `tabla_instancias` kept as `<ref missing>` (renders as plain text)
- unresolved link `capitania_a_guerra` kept as `<ref missing>` (renders as plain text)

### entidades_atipicas
- unresolved link `entidades_atipicas-lista` kept as `<ref missing>` (renders as plain text)

### fronteras
- unresolved link `fronteras-lista` kept as `<ref missing>` (renders as plain text)
- CANDIDATE for the database section (box): "Dentro de los límites que el Imperio se ponía a si mismo, delimitándos…"

### gazetteer
- unresolved link `tabla_gz_entidades` kept as `<ref missing>` (renders as plain text)
- unresolved link `tabla_gz_instancias` kept as `<ref missing>` (renders as plain text)

### gentil
- CANDIDATE for the database section (box): "Término reservado en la base de datos para categorizar lugares dentro …"

### gobernacion
- unresolved link `gobernacion-lista` kept as `<ref missing>` (renders as plain text)
- CANDIDATE for the database section (box): "La gobernación (o simplemente el gobierno), junto con la alcaldía mayo…"

### hgis_de_las_indias_gdb
- page title "Hgis de las Indias (Geodatabase)" differs from the label "Hgis de las Indias gdb"; kept as altLabel
- unresolved link `capas_adicionales` kept as `<ref missing>` (renders as plain text)
- unresolved link `servicio-datos-agregados` kept as `<ref missing>` (renders as plain text)
- unresolved link `tabla_gz_instancias` kept as `<ref missing>` (renders as plain text)
- unresolved link `tabla_cabeceras` kept as `<ref missing>` (renders as plain text)

### intendencia
- unresolved link `intendencia-lista` kept as `<ref missing>` (renders as plain text)
- CANDIDATE for the database section (box): "La intendencia es la institución por antonomasia de las llamadas "refo…"

### jurisdiccion
- unresolved link `jurisdiccion-lista` kept as `<ref missing>` (renders as plain text)

### jurisdiccion_militar
- unresolved link `capitania_a_guerra` kept as `<ref missing>` (renders as plain text)
- unresolved link `jurisdiccion_militar-lista` kept as `<ref missing>` (renders as plain text)
- CANDIDATE for the database section (box): "En algunas zonas, especialmente en areas fronterizas, había autoridade…"

### lcg
- page title "LCG (Least common geometry)" differs from the label "Lcg"; kept as altLabel

### localidad
- unresolved link `servicio-datos-agregados` kept as `<ref missing>` (renders as plain text)

### misiones
- unresolved link `misiones-lista` kept as `<ref missing>` (renders as plain text)

### nivel-audiencia
- page title "Nivel Audiencia" differs from the label "Nivel-audiencia"; kept as altLabel

### nivel-extranjero
- page title "Naciones extranjeras" differs from the label "Nivel-extranjero"; kept as altLabel

### nivel-intendencia
- page title "Nivel Intendencia" differs from the label "Nivel-intendencia"; kept as altLabel

### nivel-jurisdiccion
- page title "Nivel jurisdicción" differs from the label "Nivel-jurisdiccion"; kept as altLabel
- heading "Particularidades" inside a box/quote turned into a bold paragraph

### nivel-obispado
- page title "Nivel Obispado (y nivel arzobispado)" differs from the label "Nivel-obispado"; kept as altLabel

### nivel-partido
- page title "Nivel Partido" differs from the label "Nivel-partido"; kept as altLabel
- heading "Particularidades" inside a box/quote turned into a bold paragraph

### nivel-principal
- page title "Nivel Superior Gobierno" differs from the label "Nivel-principal"; kept as altLabel

### nivel-provincia
- page title "Nivel Provincia" differs from the label "Nivel-provincia"; kept as altLabel

### nivel-senorio
- page title "Nivel Señorío" differs from the label "Nivel-senorio"; kept as altLabel

### nivel-virreinato
- page title "Nivel Virreinatos" differs from the label "Nivel-virreinato"; kept as altLabel

### obispado
- unresolved link `obispado-lista` kept as `<ref missing>` (renders as plain text)

### partido
- unresolved link `partido-lista` kept as `<ref missing>` (renders as plain text)

### pueblo
- territory link `trujillo_obispado_qui` matches no territory; kept as `<ref missing>` (renders as plain text)
- CANDIDATE for the database section (box): "En la base de datos, interpretamos cada centro de "misión" o "doctrina…"

### s.d.
- page title "S.d." differs from the label "sine dato"; kept as altLabel

### senorio
- unresolved link `senorio-lista` kept as `<ref missing>` (renders as plain text)

### subdelegacion
- unresolved link `subdelegacion-lista` kept as `<ref missing>` (renders as plain text)

### tenencia
- unresolved link `tenencia-lista` kept as `<ref missing>` (renders as plain text)
- CANDIDATE for the database section (box): "Practicamente todos los oficiales de entidades administrativas podían …"

### the_geom_gdb
- page title "The Geom (Geodatabase)" differs from the label "The geom gdb"; kept as altLabel
- unresolved link `tabla_poligonos` kept as `<ref missing>` (renders as plain text)
- unresolved link `capas_adicionales` kept as `<ref missing>` (renders as plain text)

### villa
- territory link `chaco_fronteras_rpl` matches no territory; kept as `<ref missing>` (renders as plain text)
- territory link `ciudad_de_los_cesares_fronteras_rpl` matches no territory; kept as `<ref missing>` (renders as plain text)
- territory link `banda oriental_jurisdiccion_rpl` matches no territory; kept as `<ref missing>` (renders as plain text)

### virreinato
- unresolved link `virreinato-lista` kept as `<ref missing>` (renders as plain text)

### workflow_database
- page title "Workflow" differs from the label "Workflow database"; kept as altLabel
- unresolved link `tabla_LCG_Alle_Niveaus` kept as `<ref missing>` (renders as plain text)
- unresolved link `tabla_LCG_ZZZ` kept as `<ref missing>` (renders as plain text)
- unresolved link `tabla_Niveles` kept as `<ref missing>` (renders as plain text) (×4)
- unresolved link `tabla_gz_info_1` kept as `<ref missing>` (renders as plain text) (×6)
- unresolved link `tabla_cabeceras-entidades` kept as `<ref missing>` (renders as plain text)
- unresolved link `tabla_cabeceras` kept as `<ref missing>` (renders as plain text) (×5)
- unresolved link `tabla_entidades` kept as `<ref missing>` (renders as plain text) (×2)
- unresolved link `tabla_infotable` kept as `<ref missing>` (renders as plain text) (×2)
- unresolved link `tabla_gz_entidades` kept as `<ref missing>` (renders as plain text) (×2)
- unresolved link `tabla_gz_iglesia` kept as `<ref missing>` (renders as plain text) (×2)
- unresolved link `tabla_gz_categoria` kept as `<ref missing>` (renders as plain text) (×2)
- unresolved link `tabla_gz_cabildo` kept as `<ref missing>` (renders as plain text) (×2)
- unresolved link `tabla_gz_nombres` kept as `<ref missing>` (renders as plain text) (×2)
- unresolved link `tabla_gz_the_geom` kept as `<ref missing>` (renders as plain text) (×2)
- unresolved link `tabla_fuentes` kept as `<ref missing>` (renders as plain text) (×2)
- unresolved link `tabla_entidades_wiki` kept as `<ref missing>` (renders as plain text) (×2)
- unresolved link `tabla_entidades_fuentes` kept as `<ref missing>` (renders as plain text) (×2)
- unresolved link `fc_adm_tratados` kept as `<ref missing>` (renders as plain text)
- unresolved link `fc_com_correo_maritimo` kept as `<ref missing>` (renders as plain text)
- unresolved link `fc_com_correo_terrestre` kept as `<ref missing>` (renders as plain text)
- unresolved link `fc_com_flotas` kept as `<ref missing>` (renders as plain text)
- unresolved link `fc_nat_erupciones` kept as `<ref missing>` (renders as plain text)
- unresolved link `fc_nat_lagos` kept as `<ref missing>` (renders as plain text)
- unresolved link `fc_nat_rios` kept as `<ref missing>` (renders as plain text)
- unresolved link `fc_nat_terremotos` kept as `<ref missing>` (renders as plain text)
- unresolved link `fc_nat_tsunamis` kept as `<ref missing>` (renders as plain text)
- unresolved link `fc_soc_indigenas_general` kept as `<ref missing>` (renders as plain text)
- unresolved link `fc_soc_indigenas_puntos` kept as `<ref missing>` (renders as plain text)
- unresolved link `servicio-datos-agregados` kept as `<ref missing>` (renders as plain text)
- unresolved link `servicio-territorios` kept as `<ref missing>` (renders as plain text) (×2)

## Validation

- no schema errors
- 105 warnings (unresolved links, listed per concept above)
