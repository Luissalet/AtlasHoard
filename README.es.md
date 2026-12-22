# Atlas's Hoard

Almacenamiento compartido local para la familia Hoard: carpetas de proyecto normales que contienen archivos vivos compartidos y los archivos nativos de cada aplicación.

[Read in English](README.md)

## Qué es

Atlas's Hoard da a los proyectos un lugar común en disco. Todas las aplicaciones miembro de un proyecto resuelven la misma ruta original por el ID del archivo, de modo que registrar un PNG nunca lo copia ni lo edita, y los originales siguen abriéndose con sus rutas normales aunque Atlas esté parado. Los metadatos (proyectos, IDs de archivo, revisiones, anclas, resultados derivados) viven aparte, en `data/`. La pertenencia a un proyecto gobierna la API, no los permisos de Windows: un proceso con acceso al disco puede abrir los archivos; Atlas no es una caja aislada.

```text
HoardStorage/
  coleccion-de-otono-<id>/
    shared/
      portada.png
      referencias.pdf
    hoards/
      writer/
      lumiere/
      prospero/
```

Cada aplicación conserva su propia base de datos. Atlas sigue las rutas de los originales y actualiza las revisiones registradas al registrar, resolver o comprobar un archivo. El almacenamiento y los metadatos son locales.

## Qué hace

**La pantalla**
- A la izquierda, los proyectos con su filtro, los fijados, los recientes y la búsqueda en todos los proyectos. En el centro, el proyecto abierto con **Archivos**, **Encargos**, **Resultados** y **Anclas**. A la derecha, el detalle del archivo elegido o del proyecto.
- Los archivos se ven en lista, que se ordena por cualquier columna, o en un tablero con el contenido de cada uno. El filtro busca por nombre o ruta mientras se escribe, y se combina con la carpeta y con si están en su sitio.
- Al abrir un archivo (doble clic o Intro) un texto se lee sobre papel y se edita ahí mismo, una tabla se cambia celda a celda (`atlas_table_edit`) y lo demás se ve a su tamaño. Cada guardado se deshace. Lo que propone una app aparece en su frase o en su celda.
- **Espacio** da un vistazo a lo elegido y **Ctrl+K** reúne las acciones de Atlas, la búsqueda de archivos y proyectos, y en qué se puede convertir lo elegido. Los archivos se arrastran a otras apps, a la bandeja o desde el escritorio al proyecto. Con Ctrl o Mayús se eligen varios.
- En claro y en oscuro, en castellano o en inglés según el navegador, y en el móvil con un panel cada vez.

**Proyectos**
- Crea un proyecto con nombre, propietario, objetivo opcional, ámbito e IDs de los Hoards participantes. Cada participante recibe una carpeta nativa en `hoards/`.
- **Editar proyecto** permite cambiar el nombre, el objetivo, los participantes y el estado activo o archivado. Atlas solo envía los campos modificados. Los borradores se conservan al cerrar el editor y al actualizar la vista dentro de la página. Renombrar o archivar conserva las rutas, los IDs de archivo y las revisiones. Quitar un participante conserva su carpeta y sus archivos.
- Un buscador en la barra lateral filtra proyectos por nombre y objetivo (todas las palabras, sin distinguir mayúsculas ni acentos), estado y esfera, sin perder los formularios abiertos.

- **Proyectos fijados** conserva accesos directos en la barra lateral. Fija o quita el proyecto abierto desde su detalle o con Ctrl+K.
- **Abiertos recientemente** conserva accesos directos a proyectos y fichas de archivo en el mismo navegador.
- **Pendientes del proyecto** reúne los archivos ausentes y los resultados afectados por una ausencia o por un cambio en las revisiones registradas. Los enlaces del resultado abren las revisiones exactas de sus orígenes y su salida.
- El detalle del proyecto reúne lo que hay **por revisar**, las formas de **traer archivos** y lo que sirve para **preparar y enlazar**. **Envíos sin confirmar** abre los intercambios con ese filtro. **Ir a conjuntos guardados** abre el panel y lleva el foco a su buscador cuando hay conjuntos.

**Archivos**
- **Subir archivos a Compartidos** añade uno o varios archivos desde el navegador y registra cada carga terminada. Si el nombre ya está en uso, Atlas elige uno disponible.
- **Qué depende de este archivo** enumera lo que se hizo con un archivo registrado: resultados reutilizables, copias de trabajo, los conjuntos y cuadernos a los que se envió y las figuras, relatos y modelos hechos con ellos, con los documentos a los que llegó cada figura. Tras un cambio nombra los que se quedan atrás, respeta los que el cambio no toca y deja fuera el trabajo de otros proyectos. Un botón envía la revisión actual a Nightingale con el esquema de la última vez (`atlas_file_impact`).
- **Encargos** convierte un encargo terminado en una receta con entradas, pasos ordenados y salidas comprobables (`atlas_playbook_from_project`, `atlas_playbook_save`). Al empezarla con otros archivos crea una carpeta con una subcarpeta por paso y una guía `ENCARGO.md`. Cada salida se comprueba (formato, columnas, filas o texto) antes de darla por hecha, y el encargo se retoma en el paso siguiente. Si cambia una entrada, solo piden rehacerse los pasos que la usaron (`atlas_playbook_start`, `atlas_run`, `atlas_run_step_done`).
- **Registrar archivo** pide una ruta relativa como `shared/portada.png` y un título descriptivo opcional. Registrar una ruta existente conserva su ID y actualiza la revisión. Cada archivo tiene un ID, una URI `hoard://atlas/file/<id>`, una revisión SHA-256 y un tamaño.
- El detalle de un archivo muestra su vista previa, tipo, tamaño, ruta, aplicación y revisión. **Copiar dirección** copia su URI. **Volver a leer** lee el original y refresca los metadatos registrados (un archivo ausente conserva su última revisión registrada, indicada como tal). La inspección por hash se limita a 512 MiB por archivo; los archivos mayores pueden seguir usándose en las carpetas del proyecto.
- **Origen y derivados** abre desde la ficha los archivos de origen y los derivados registrados, con la operación y la versión de cada resultado. **Publicar dependencia** enlaza la salida con su origen en la memoria central e incluye las revisiones exactas. **Publicar vínculos del resultado** publica todos sus orígenes desde los pendientes o los derivados de una revisión.
- **Descargar original** guarda el archivo registrado en el dispositivo desde el resultado de búsqueda o la ficha.
- **Vista previa de imagen** muestra las imágenes compatibles con el navegador en el resultado de búsqueda y en la ficha. La imagen se carga al desplegar la vista. En **Revisiones y sus derivados**, la vista de imagen muestra la revisión seleccionada.
- **Conservar revisiones del resultado** guarda en un paso los bytes disponibles de la salida y de todos los orígenes registrados. Indica qué revisiones no se pudieron guardar y enlaza su ficha.
- **Descargar resultado en ZIP**, desde los pendientes del proyecto o los derivados de una revisión, reúne la salida y los orígenes en sus revisiones registradas. El manifiesto incluye la receta y señala qué revisiones ya no están disponibles. **Guardar resultado como conjunto** reúne sus referencias exactas y ofrece abrir el conjunto.
- **Guardar conjunto de referencias** conserva una selección con nombre, en orden y con las revisiones registradas al guardarla. Desde **Conjuntos guardados** se puede abrir cada revisión, copiar el conjunto en JSON, descargar en ZIP sus revisiones disponibles o quitarlo. El manifiesto del ZIP indica las revisiones cuyos bytes faltan. **Comprobar conjunto con los originales** indica qué archivos han cambiado o faltan y abre la revisión actual de los modificados. **Conservar revisiones del conjunto** guarda de una vez los bytes que aún están disponibles e indica el estado de cada archivo. **Copiar enlace al conjunto** abre y enfoca ese conjunto en el proyecto. **Buscar conjuntos** filtra los guardados por nombre o título de archivo. **Cambiar nombre del conjunto** conserva su enlace y sus revisiones. **Ordenar y editar referencias** cambia el orden o quita una revisión del conjunto. **Duplicar conjunto** abre una copia independiente con las mismas revisiones en orden. **Crear copia con las revisiones actuales** reúne las versiones actuales disponibles. Si falta un original, la copia conserva su referencia guardada e indica si todavía dispone de esos bytes.
- **Descargar selección en ZIP** usa los archivos elegidos en **Preparar referencias**. Incluye los originales disponibles y un manifiesto con sus huellas y los archivos ausentes.
- **Intercambios del proyecto** reúne los envíos y las recepciones del proyecto. Permite filtrar los envíos sin confirmar, retomarlos y abrir la revisión exacta o el resultado recibido. **Buscar intercambios** filtra por archivo, origen, destino o etiqueta. **Retomar envíos visibles** consulta o retoma en un paso los envíos sin confirmar que coinciden. **Guardar recepciones como conjunto** reúne las recepciones visibles con sus revisiones confirmadas. **Añadir recepciones a un conjunto** incorpora las revisiones exactas que falten en un conjunto existente. **Copiar enlace de intercambios** abre el proyecto con la búsqueda y el filtro elegidos.
- **Envíos de la familia** muestra los envíos pendientes, sin confirmar y confirmados del archivo. Desde la ficha se puede retomar el mismo encargo y abrir el resultado confirmado.
- **Entregas de otras aplicaciones** muestra el origen y la huella confirmada de cada archivo recibido. Una aplicación de la familia puede confirmar un archivo ya subido y recuperar el mismo recibo. **Guardar origen en el proyecto** añade el enlace y su localizador a las referencias de la familia desde la ficha o los intercambios. **Publicar origen en la memoria** vincula el archivo con su origen usando la revisión recibida y el localizador que entregó la aplicación. Los recibos de tablas de diseño muestran también la revisión del diseño, su enlace y los nombres de las columnas.
- **Revisiones y sus derivados** muestra las huellas observadas, abre los resultados hechos con la revisión seleccionada y ofrece descargarla cuando sus bytes siguen disponibles. **Conservar revisión** guarda esos bytes en Atlas para poder descargarlos después de editar el original. **Copiar enlace de revisión** lleva directamente a esa huella y a sus derivados. **Añadir revisión a un conjunto** incorpora la versión elegida a una selección guardada.
- **Crear y abrir copia de trabajo** registra un archivo compartido con los bytes de la revisión elegida. La revisión de origen y el archivo nuevo conservan enlaces entre sí. **Publicar origen de la copia** comparte esa revisión exacta con la memoria central.
- **Comparar revisiones** muestra las líneas añadidas y retiradas entre dos revisiones de texto. Informa cuando la comparación es parcial o faltan bytes.
- **Vista previa de PDF** muestra la primera página desde el resultado de búsqueda o la ficha cuando está disponible PyMuPDF. También permite abrir el PDF completo en otra pestaña. En **Revisiones y sus derivados**, ambas acciones usan los bytes de la revisión elegida.
- **Vista previa de tabla** muestra el encabezado y las primeras filas de un CSV o TSV desde el resultado de búsqueda o la ficha. En **Revisiones y sus derivados**, la vista de tabla lee la revisión elegida.
- **Vista previa de texto** muestra el comienzo de un archivo registrado en UTF-8 o UTF-16 desde su ficha o desde un resultado de búsqueda. **Vista previa de esta revisión** lee la versión elegida en **Revisiones y sus derivados** e indica cuándo la muestra es parcial. **Ver líneas** permite consultar un intervalo numerado en cualquier punto de esa revisión y muestra el total de líneas.
- **Recuperar archivo movido** aparece en la ficha de un archivo ausente. Actualiza su ubicación dentro del proyecto y conserva su dirección, anclas e historial de revisiones.
- **Registrar archivos de una carpeta** detecta archivos sin registrar en una carpeta compartida o nativa. Permite registrar varios de una vez y conserva seleccionados los que requieren reintento.
- **Buscar archivos en todos los proyectos** consulta las referencias registradas desde la barra lateral, filtra por ámbito o disponibilidad y abre la ficha exacta del archivo. **Copiar dirección** copia su referencia de familia. **Añadir enlace al proyecto abierto** guarda la dirección y el archivo permanece en su carpeta original. La dirección del navegador conserva la búsqueda y los filtros al volver desde un resultado.
- **Buscar archivos en todos los proyectos** también se abre con **Ctrl+K** o **⌘K** desde cualquier vista.
- **Búsquedas fijadas** guarda en Atlas la consulta y sus filtros. Se fija desde los resultados y se vuelve a abrir o se quita desde la lista.
- Búsqueda de archivos registrados por título o ruta (todas las palabras, sin distinguir mayúsculas ni acentos), por carpeta compartida o nativa y por presencia. Busca en los metadatos registrados, no en el contenido de los archivos ni en carpetas sin registrar.
- **Referencias a fuentes externas** (**Añadir referencia externa**): un archivo que debe quedarse en otra carpeta se enlaza como solo lectura; Atlas conserva su ruta absoluta, tamaño y SHA-256 sin copiarlo. **Comprobar** refresca la revisión, **Copiar ruta original** copia la ruta. Las fuentes enlazadas pueden ser entradas de resultados derivados pero nunca salidas. `atlas_file_import` es la copia única explícita para el operador (nunca sobrescribe y necesita un sistema de archivos con enlaces duros). Véase [docs/EXTERNAL-SOURCES.es.md](docs/EXTERNAL-SOURCES.es.md).

**Resultados reutilizables**
- Atlas guarda referencias a resultados ya producidos por las aplicaciones que hacen el OCR, la transcripción, la indexación o la inferencia. En **Resultados reutilizables**, **Registrar resultado** vincula una salida registrada con sus archivos de origen y su receta. Cada entrada guardada muestra las revisiones de los orígenes y de la salida, y la receta completa. **Comprobar ahora** contrasta esas revisiones con los archivos del disco.
- La consulta recibe un proyecto, los IDs de origen y una receta. Para reutilizar un resultado deben coincidir los hashes de los orígenes y de la salida, y la receta exacta, con la operación y la versión, más las opciones y la revisión del modelo cuando proceda. La publicación registra las revisiones de origen usadas para producir la salida. Si difieren de las actuales, Atlas rechaza la publicación.

**Encargos que se hacen solos**
- Un paso de una receta puede decir qué hace (`make: {"to": "deck/pptx"}`): al empezar el encargo se pide la conversión al Hub, el resultado llega a la carpeta del paso, se comprueba y se sigue con el siguiente. El encargo se para en un paso para una persona o en un problema, y sigue desde ahí (`atlas_run_work`). `atlas_step_options` enumera lo que la familia sabe hacer con un archivo o con una clase de material.
- Un encargo que se sigue mira sus entradas: cuando una cambia, solo se rehacen los pasos que la usaron, sobre los mismos archivos. Lo que sustituyen queda entre sus revisiones.

**Desde otras apps y hacia ellas**
- Lo que tenga otra app se puede guardar en un proyecto (`atlas_material_save`): un documento, una imagen, una grabación, una pieza, un texto o un enlace. El archivo conserva la dirección y la revisión de donde salió, y el mismo contenido no se guarda dos veces.
- Los proyectos, archivos, encargos y pasajes marcados se ven y se cogen desde el Hub, cada uno como lo que es: una foto es una imagen, un CSV una tabla, un DOCX también Markdown (`x-family.materials`).

**Cambios que propone una app**
- Una app puede cambiar un texto, una tabla o los datos de un proyecto sin tocarlos: cada frase, celda, fila o dato se guarda aparte con su valor de antes y el de después, para conservarlo o descartarlo uno a uno, y cualquier decisión se deshace. Lo que un asistente escribe directamente también se apunta frase a frase y celda a celda, y la página Cambios del Hub lo deshace sin tocar lo que hayas editado después.
- `atlas_file_write` cambia el texto de un archivo en su codificación y guarda la revisión que tenía. En una tabla solo se escriben las filas que cambian.

**Anclas multimodales**
- Marca un lugar exacto de la revisión de un archivo registrado: rango de texto, celdas, página y rectángulo de un PDF, región de imagen, intervalo de audio o vídeo, pieza 3D (GLB, glTF, OBJ o STL) o símbolo de código, con comentarios.
- Cuando se registra o refresca una revisión nueva, Atlas vuelve a localizar cada ancla y la anota como intacta, movida, cambiada o perdida en esa revisión; las anclas y sus comentarios siguen fijados a la revisión en la que se hicieron. La pestaña **Anclas / Anchors** del proyecto las lista por archivo y revisión y crea anclas de texto, celdas, PDF y otras desde campos de formulario. Las posiciones de texto en PDF y la página de la vista previa necesitan los paquetes opcionales de `pip install ".[documents]"`. Véase [docs/ANCHORS.es.md](docs/ANCHORS.es.md).

**Contexto**
- `atlas_context` prepara un contexto acotado con el objetivo, el ámbito, los participantes y hasta veinte referencias a archivos seleccionados. Actualiza sus revisiones y devuelve metadatos. El campo `trust` indica al agente que use el contenido de los archivos únicamente como material de trabajo y lo excluye como fuente de instrucciones.
- En **Archivos**, **Preparar referencias** permite seleccionar archivos registrados del proyecto, incluidas las referencias externas, y copiar o descargar el JSON que devuelve Atlas. Con la selección vacía exporta solo el contexto del proyecto.

## Cómo arrancarlo

En Windows, abre **Iniciar Atlas's Hoard.cmd**, o ejecuta:

```sh
git clone https://github.com/Luissalet/AtlasHoard.git
cd AtlasHoard
python -m atlas_hoard   # http://127.0.0.1:5203
```

En Linux y macOS, `python3` en lugar de `python`.

El servidor local requiere Python 3.11 o posterior y funciona con la biblioteca estándar. La interfaz está en castellano y en inglés, según el idioma del navegador. El servidor escucha en la interfaz local de bucle invertido, en `http://127.0.0.1:5203` por defecto. Usa `--port PUERTO` para cambiar el puerto, `--data-dir RUTA` para elegir otro directorio de metadatos y `--no-browser` para arrancar sin abrir el navegador.

`--root RUTA` fija la ubicación del almacenamiento compartido y se recuerda en el directorio de metadatos. En Windows, la ubicación predeterminada es `HoardStorage` dentro del directorio de desarrollo si este existe. En caso contrario, se usa `HoardStorage` en la carpeta personal. Si una instalación ya tiene proyectos, conserva su raíz salvo que migres los archivos.

1. Crea un proyecto y escribe los IDs de los Hoards participantes.
2. Copia la ruta de **Compartidos** y guarda allí tu archivo con cualquier editor.
3. Regístralo por su ruta relativa, por ejemplo `shared/portada.png`.
4. Los participantes resuelven el mismo archivo por su ID; nadie recibe una copia.

## Conexión con Faustus y el Hub

La integración con el Hub se declara en `faustus-plugin.json`. Atlas usa la identidad del solicitante que le facilita el Hub para comprobar el acceso al proyecto. El cliente Python de la familia es `hoard_link.fam_workspace`. Atlas ofrece `GET /api/health` para comprobar que está listo y las rutas autenticadas `GET /api/status`, `GET /api/agent/tools` y `POST /api/agent/call` para consultar el estado, descubrir herramientas y llamarlas. Los resultados de archivo incluyen `path`, `uri`, `project_id` y la `revision` SHA-256 en los metadatos del archivo.

El puente MCP por stdio es `mcp_server.py`. Se conecta al servidor HTTP local mediante `ATLAS_URL` (`http://127.0.0.1:5203` por defecto) y usa el archivo de token de Atlas que indique `ATLAS_TOKEN_FILE` (`data/mcp-token` junto al puente por defecto). Ajusta ambos valores a la instancia si cambias su puerto o su directorio de metadatos.

La conexión con la familia lee `HOARD_HUB_URL`. Sus eventos usan por defecto el archivo de token de Atlas. Usa `HOARD_TOKEN_FILE` para indicar la ruta de la credencial de eventos y `HOARD_EVENTS=0` para desactivarlos.

Herramientas, por grupos:
- Proyectos: `atlas_projects` (con `query`, `state` y `sphere` opcionales), `atlas_project`, `atlas_project_create`, `atlas_project_update` (fusiona solo los campos que recibe), `atlas_location`, `atlas_context`.
- Archivos: `atlas_file_register`, `atlas_file_upload`, `atlas_file_download`, `atlas_file_lineage`, `atlas_file_preview`, `atlas_file_relink`, `atlas_file_resolve`, `atlas_files_search`, `atlas_catalogue_search`, `atlas_files_discover`, `atlas_files_register_batch`, `atlas_file_link_source`, `atlas_file_import`, `atlas_file_text`, `atlas_file_write`, `atlas_table_edit`.
- Resultados derivados: `atlas_derived_lookup`, `atlas_derived_publish`, `atlas_derived_results`.
- Anclas: `atlas_anchor_create`, `atlas_anchor_get`, `atlas_anchor_list`, `atlas_anchor_resolve`, `atlas_anchor_comment`.

Las herramientas cuyo esquema incluye `request_id` lo aceptan como valor opcional. Si el mismo solicitante repite el ID con los mismos argumentos, recupera el recibo persistente original. El recibo abarca una mutación de Atlas. Una transacción entre varios servicios requiere coordinación aparte.

**Asistente de Faustus.** El botón compartido de Hoard Link abre el panel de Faustus de la familia. Faustus gestiona la conversación, el modelo y las herramientas. Usa `ATLAS_FAUSTUS_URL` para dirigir el relevo del panel de Atlas a una dirección concreta de Faustus. La configuración compartida también lee `HOARD_FAUSTUS_URL` y `HOARD_FAUSTUS_TOKEN`.
- El panel recibe los metadatos del proyecto abierto, hasta 50 referencias a archivos, la carpeta y la pestaña actuales, los filtros de proyecto y, cuando están abiertos, los detalles de archivo o un resumen de la búsqueda.
- Los formularios abiertos pueden compartir campos sin guardar mediante el evento `atlas:context-request` (creación y edición de proyectos, registro de archivos, referencias externas, exportación de referencias y resultados reutilizables). Al acabar un turno, Atlas actualiza el proyecto en la misma vista y conserva el foco y el cursor en el editor de proyectos o el formulario de registro de archivos.
- El relevo se monta bajo `/api/copilot/*` (exige sesión o token, salvo el script del lanzador) y el script de la página se sirve en `/copilot-context.js`. La política de seguridad de contenido se mantiene estricta.
- `GET /api/copilot/info` devuelve los metadatos locales y el último destino conocido. Al abrir el panel, el lanzador consulta `?recheck=1` para localizar el destino actual.

**Relacionado en la familia.** Al final del detalle de un proyecto o de un archivo, **Relacionado en la familia** muestra lo que saben del proyecto las demás apps Hoard (enlaces guardados, actas, documentos...), agrupado por aplicación; cada entrada abre el sitio exacto en su app (teclado: flechas, Inicio, Fin, Intro). La página solo envía la URI del proyecto (`hoard://atlas/project/<id>`). El servidor arma la consulta con el nombre y el objetivo guardados del proyecto y pregunta siempre en la esfera del propio proyecto, diga lo que diga la petición; ignora `title`, `text` y `scope` de la página. El servidor de la biblioteca estándar atiende `GET /api/family/related?uri=` (o `?project=<id>`) y `GET /api/family/related/open?uri=&locator=` tras la misma comprobación de sesión o token que el resto de la API, y sirve el elemento común `<hoard-related>` en `GET /api/family/related.js` sin sesión (es un guion estático). La memoria tiene 1,5 s; si tarda o no está, aparece un aviso breve con **Reintentar** y ningún hilo de petición queda ocupado más tiempo. Los iconos de las apps que da el hub se omiten (la política de la página solo carga imágenes de Atlas), así que cada app muestra su inicial. La página no pregunta nada si lleva `data-private`.

**Memoria central.** Desde **Memoria central** en el proyecto se puede consultar o publicar su referencia, la de un archivo registrado o la de un ancla. Atlas comparte la dirección estable, el título y el ámbito y conserva las fichas que ya existen.

**Conjuntos por revisión.** En **Revisiones y sus derivados**, abre **Enviar revisión de tabla** y elige su columna clave. Atlas conserva los bytes del CSV o TSV y vincula el conjunto confirmado a esa revisión.

**Conjuntos de datos.** Usa **Crear conjunto en Nightingale** en la ficha de un archivo tabular para enviar el original. La ficha de origen y las referencias guardadas del proyecto conservan los enlaces directos a los conjuntos. **Publicar origen** registra en la memoria central el vínculo del conjunto con este archivo.

**Pasajes anclados.** Abre **Enviar pasajes anclados** en la ficha, elige un cuaderno y selecciona los pasajes en el orden de envío. Atlas conserva la revisión original de cada ancla y el enlace confirmado al cuaderno. **Enviar pasajes del conjunto** reúne los pasajes de sus revisiones en orden y conserva el recibo en el propio conjunto. Desde **Enviar pasajes de esta revisión** puedes elegir las anclas de la versión seleccionada y abrir sus cuadernos confirmados.

**Fuentes de cuaderno.** Usa **Añadir como fuente al cuaderno** desde una ficha para registrar el archivo original en una asignatura. Hypatia lo lee en su ubicación y se encarga de indexarlo.

**Tarjetas de estudio.** Crea una tarjeta en Hypatia desde un proyecto o un archivo registrado. La tarjeta conserva la dirección de su origen en Atlas.

**Enlaces de la familia.** **Vincular en la memoria** publica la relación del proyecto con un enlace guardado e incluye el localizador en su etiqueta. Desde «Relacionado» puedes guardar una sugerencia en el proyecto con su título y localizador. Busca en la memoria dentro del ámbito del proyecto. Puedes abrir el resultado directamente o guardarlo en el proyecto desde la lista. En **Enlaces guardados de la familia** puedes guardar una dirección en el proyecto y volver al elemento y al lugar exactos. Otras aplicaciones pueden guardar una dirección con `atlas_family_reference_save`. Un `hoard://<app>/<tipo>/<id>` escrito en el objetivo de un proyecto, la ficha de un archivo o los comentarios de un ancla se convierte en un enlace «app · título» que abre el sitio exacto en su aplicación (el servidor de la biblioteca estándar responde `GET`/`POST /api/family/open` y `/api/family/open/describe` detrás de su sesión y sirve `/api/family/uri-links.js`). Los identificadores y la referencia del propio archivo siguen como texto. Un proyecto o archivo desconocido o ajeno se rechaza a propósito en la ruta de relacionados (sin «Reintentar»).

**Abrir por URI.** Las direcciones de familia abren un proyecto compartido, un archivo registrado, un ancla o un resultado derivado guardado. Atlas selecciona y resalta el elemento en su proyecto.

**Skills.** El manifiesto solicita `shared-project-files`, `revision-aware-media` y `verification-loop` de la biblioteca de skills de la familia. Cuando hay skills disponibles, el puente por stdio ofrece indicaciones y las herramientas `skills_list`, `skill_read`, `skills_library` y `skills_assign`. Usa `HOARD_SKILLS=0` para desactivar esta integración en el puente.

## Estructura del proyecto

| Ruta | Contenido |
|---|---|
| `atlas_hoard/` | servidor, almacén, anclas, contratos, «Relacionado en la familia» (`family_related.py`) |
| `atlas_hoard/ui/` | interfaz web |
| `atlas_hoard/hoard_link/` | biblioteca de la familia incluida (conserva su licencia y atribución) |
| `mcp_server.py` | puente MCP por stdio |
| `faustus-plugin.json` | manifiesto del plugin |
| `docs/` | anclas y referencias a fuentes externas (en español e inglés) |
| `tests/` | pruebas de Python y JS |
| `data/` | metadatos y token (no versionados) |

## Pruebas

Instala las dependencias opcionales de pruebas de Python en un entorno de desarrollo y usa Node.js para las pruebas de JavaScript.

```powershell
python -m pip install ".[test]"
python -m pytest tests
node --test tests/copilot-context.test.mjs tests/anchors-ui.test.mjs tests/external-references.test.mjs
```

Las pruebas usan carpetas aisladas y datos sintéticos.

## Licencia

MIT.

La herramienta de solo lectura `atlas_link_health` acepta una llamada HTTP autenticada sin argumentos. Devuelve el ID y la versión de la app sin consultar los proyectos.
