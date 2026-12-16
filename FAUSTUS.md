# Atlas's Hoard para Faustus

Disco compartido local de la familia Hoard: proyectos con archivos compartidos
vivos y carpetas nativas por Hoard, revisiones por hash, referencias externas de
sólo lectura y resultados derivados reutilizables. Atlas no ejecuta
transformaciones y no modifica los originales.

## Registro en lote

`atlas_files_discover` devuelve las rutas relativas sin registrar de la carpeta compartida o nativa elegida. `atlas_files_register_batch` recibe esas rutas y devuelve los archivos registrados y los errores por archivo. Repetir una ruta conserva el identificador original. Las dos herramientas están disponibles por API y MCP.

## Subida desde el navegador

`atlas_file_upload` añade un archivo a Compartidos. Envía los fragmentos en base64 con el mismo `upload_id`, nombre y tamaño total, e indica el desplazamiento en bytes de cada fragmento. Los fragmentos ya recibidos se pueden repetir. El último devuelve la ficha registrada. Si el nombre está en uso, Atlas elige uno disponible.

## Origen y derivados

`atlas_file_lineage` devuelve los orígenes y las salidas registradas de un archivo. Cada vínculo incluye el resultado, la operación, la versión y las dos revisiones guardadas. En la ficha se puede abrir directamente cada archivo relacionado.

`atlas_file_lineage_publish` recibe un resultado y uno de sus archivos de origen. Publica las fichas de archivo que falten y envía la relación `derived_from` desde la salida hasta el origen.

## Vista previa de texto

A partir del identificador de un recibo, `atlas_delivery_origin_save` guarda la URI y el localizador de su origen en las referencias de familia del proyecto. Si ya existe el enlace, conserva el título que tenía. `atlas_delivery_origin_publish` publica el vínculo en la memoria central con la revisión de la recepción y el localizador que llegó con ella.

`atlas_result_lineage_publish` publica los vínculos de un resultado con todos sus orígenes en la memoria central. Incluye la huella y el enlace directo de la salida y del origen de cada vínculo, e informa del estado de cada publicación.

`atlas_result_keep` conserva la salida de un resultado y sus orígenes en las revisiones registradas. Informa del estado y del enlace a la revisión de cada archivo.

`atlas_reference_set_from_result` guarda la referencia a la salida y las de sus orígenes, con las huellas registradas en el resultado.

`atlas_result_bundle` devuelve la dirección del ZIP de un resultado. El manifiesto registra la receta, la identidad y la huella exacta de cada archivo. Solo incluye bytes que coincidan con esas huellas y marca las revisiones no disponibles.

`atlas_reference_set_save` guarda una selección ordenada con las huellas y los enlaces directos de la revisión observada de cada archivo. `atlas_reference_sets` recupera esos conjuntos y `atlas_reference_set_get` devuelve uno de ellos con su dirección de apertura. **Ir a conjuntos guardados**, en los accesos del proyecto, abre la lista y enfoca su buscador cuando hay conjuntos. `atlas_reference_set_edit_entries` mueve una revisión exacta a una posición o quita su referencia. El ZIP y el envío de pasajes usan el orden guardado. `atlas_reference_set_copy` duplica las referencias en el mismo orden y devuelve un enlace propio para la copia. Con `use_current: true`, usa las revisiones actuales disponibles, reúne una sola vez cada referencia exacta y conserva la revisión guardada de los originales ausentes.

La vista **Conjuntos guardados** permite buscar por nombre del conjunto o título de archivo con los datos que devuelve `atlas_reference_sets`.

`atlas_reference_set_rename` cambia su nombre y conserva la dirección y las revisiones. `atlas_reference_set_remove` retira el conjunto del catálogo. La función conserva referencias y las fichas muestran la disponibilidad de los bytes de cada revisión.

Con `atlas_reference_set_from_deliveries`, los recibos indicados se convierten en un conjunto que conserva las revisiones recibidas y el orden de la selección. Al pasar el `id` de un conjunto existente, se incorporan al final las referencias exactas que falten y se devuelve el número añadido en `added`.

`atlas_reference_set_add_revision` incorpora a un conjunto una versión registrada mediante su URI y su huella exacta. Repetir la referencia conserva una sola entrada y las revisiones distintas mantienen entradas propias.

`atlas_reference_set_check` refresca los originales y devuelve el estado de cada uno respecto a la huella guardada, con el enlace a su revisión actual cuando está disponible.

`atlas_reference_set_keep` conserva los bytes de las revisiones todavía disponibles de un conjunto e indica el estado de cada referencia.

`atlas_reference_set_bundle` devuelve la dirección del ZIP de un conjunto guardado. El manifiesto mantiene el orden y las huellas del conjunto. Cada archivo incluido coincide con la revisión guardada.

`atlas_project_bundle` devuelve la dirección de descarga para los archivos seleccionados en un proyecto. La descarga genera un ZIP de los originales disponibles y un manifiesto con su orden, dirección y huella efectiva. El manifiesto indica también los archivos ausentes o que no se pudieron abrir.

En la interfaz, **Buscar intercambios** filtra los recibos por texto junto al estado. El enlace de la vista conserva ambos campos.

`atlas_project_handoffs` devuelve los envíos y recepciones del proyecto, con sus recibos y enlaces a las revisiones registradas. La vista del proyecto permite retomar un envío con la misma operación disponible en la ficha. `atlas_project_handoffs_resume` retoma los identificadores indicados dentro del proyecto y devuelve sus recibos individuales. La acción **Retomar envíos visibles** usa el filtro y la búsqueda actuales. La dirección del proyecto puede incluir `handoffs=all`, `handoffs=pending` o `handoffs=incoming` para abrir ese filtro. **Envíos sin confirmar**, en los accesos del proyecto, abre directamente el filtro `handoffs=pending`.

`atlas_file_outgoing_deliveries` lista los envíos de un archivo. `atlas_file_delivery_resume` consulta `family_delivery_get` en el destino y, si hace falta, repite el sobre guardado con el mismo identificador. Los resultados confirmados quedan en la ficha y en las referencias del proyecto.

`register_work_file` recibe el sobre de entrega v1 con `payload.upload_id`, `mime`, `sha256`, `size_bytes` y `label`. Recupera la ficha del archivo subido al proyecto, coteja sus bytes y devuelve la URI y la revisión confirmada. `family_delivery_get` recupera el recibo por `request_id`. La ficha muestra las entregas y abre el origen con su localizador mediante `atlas_file_deliveries`.

`register_design_table` admite el mismo sobre con `payload.table`, `design` y `columns`. Coteja la revisión del archivo registrado en el proyecto, devuelve su referencia con el localizador de la tabla y conserva el diseño y las columnas en el recibo. La ficha de Atlas muestra el enlace al diseño.

`atlas_file_revision_keep` conserva los bytes de una revisión que todavía está disponible en Atlas. La misma descarga por huella sirve esa copia después de editar el original.

`atlas_file_revision` refresca la huella actual, resuelve una revisión por número o huella y muestra qué archivos derivados la usaron. Si se sustituyeron sus bytes, devuelve `revision_unavailable` y conserva los enlaces de procedencia. `view_url` abre la ficha con esa revisión seleccionada, aunque sus bytes ya no estén disponibles. `image_preview_url` sirve la imagen exacta de una revisión disponible. Para PDF, `pdf_page_url` muestra la primera página y `pdf_preview_url` abre el PDF completo de esa revisión.

Los resultados del catálogo y la ficha incluyen `pdf_preview_url` para abrir el PDF original completo y `pdf_page_url` para ver la primera página en PNG. La imagen se genera con PyMuPDF cuando está disponible.

`atlas_file_revision_copy` crea un archivo registrado en la carpeta compartida con los bytes exactos de una revisión disponible. Devuelve la copia y el enlace a su revisión de origen. `atlas_file_revision` lista las copias registradas y `atlas_file_lineage` muestra el origen de la copia.

`atlas_file_revision_origin_publish` publica la relación de una copia de trabajo con su archivo de origen. Conserva la huella y la dirección de la revisión que se copió, aunque cambie el original o la propia copia.

Al pasar una huella o un número de revisión a `atlas_file_table_preview`, la muestra contiene el encabezado y hasta doce filas de esa versión. La respuesta incluye su huella y avisa si faltan los bytes o la muestra es parcial.

`atlas_file_preview` acepta una huella o un número de revisión para mostrar el comienzo del texto de esa versión. Si los bytes faltan, devuelve `revision_unavailable`. `atlas_file_lines` recibe `file_id`, la huella `revision` y las líneas `first_line` y `last_line` (desde 1, ambas incluidas). Comprueba la huella mientras lee, devuelve hasta 8192 caracteres con el total de líneas y señala una vista parcial con `truncated`.

`atlas_file_revision_compare` admite `before` y `after` por número o huella. Compara los primeros 32 KiB de texto y devuelve las líneas con sus diferencias. Indica si la vista es parcial o qué lado ya no está disponible.

`atlas_file_download` admite `revision`. La ruta de descarga coteja esa huella antes de enviar los bytes. Sin `revision`, `atlas_file_download` devuelve el nombre original y la ruta HTTP local de descarga. Esa ruta entrega los bytes del archivo con la sesión o las credenciales de agente de Atlas.

Las fichas y los resultados de `atlas_catalogue_search` incluyen `image_preview_url` cuando el archivo registrado está disponible y admite vista previa de imagen. Atlas carga la imagen al desplegar la vista.

`atlas_file_table_preview` devuelve el encabezado y hasta doce filas de un CSV o TSV registrado. Indica si la vista es parcial y avisa cuando el archivo falta o no se puede leer.

`atlas_file_preview` devuelve el comienzo de un archivo registrado en UTF-8 o UTF-16 y señala si el fragmento está truncado. Informa cuando falta el archivo, no se puede leer o su formato no tiene vista previa. La consulta conserva la revisión registrada.

## Recuperar archivos movidos

`atlas_file_relink` reasocia un archivo registrado con una ruta existente dentro del mismo proyecto. Conserva su ID, URI, anclas y revisiones. Si cambió el contenido, registra la revisión actual y vuelve a resolver las anclas. Los archivos permanecen en sus ubicaciones en disco.

## Búsqueda entre proyectos

`atlas_catalogue_search` busca archivos registrados por título o ruta entre los proyectos accesibles. Acepta filtros de ámbito y presencia en disco. Devuelve 20 fichas por página con la URI de cada archivo. Pasa `offset` para avanzar. En el resultado se puede copiar la URI o abrir su ficha. El catálogo se enfoca con Ctrl+K, ⌘K o desde los accesos del proyecto. La dirección del navegador permite recuperar la búsqueda y sus filtros al volver desde un resultado. Desde la lista se puede guardar una URI en los enlaces del proyecto activo.

`atlas_catalogue_pin` fija una búsqueda con su texto, ámbito y disponibilidad. `atlas_catalogue_pins` lista las búsquedas fijadas y `atlas_catalogue_unpin` quita una por ID. En el navegador se pueden reabrir desde la búsqueda entre proyectos.

La lista **Abiertos recientemente** conserva las direcciones de proyectos y fichas de archivo en el navegador. En la vista Archivos, los accesos junto al título llevan a las herramientas del proyecto y sitúan el foco en el primer control de la acción.

## Proyectos fijados

`atlas_project_pins` lista los proyectos fijados con su dirección de Atlas. `atlas_project_pin_set` fija un proyecto y lo quita si recibe `pinned: false`. La vista Archivos muestra el control junto al título y la barra lateral conserva el acceso directo.

## Pendientes del proyecto

`atlas_file_impact` devuelve lo hecho a partir de un archivo en Atlas y en las aplicaciones a las que se envió. Estados: `current`, `unaffected` (el archivo cambió y el resultado saldría igual), `outdated`, `unchecked` (la revisión nueva no se ha enviado todavía a la aplicación) y `missing`. `atlas_file_dataset_send_revision` sin `row_key` ni `columns` repite el último esquema enviado.

`atlas_file_download` entrega un enlace que la aplicación solicitante abre con un GET, sin credenciales aparte. Una aplicación que recibe la referencia exacta de un archivo (dirección y huella) puede leer esa revisión aunque no figure entre los miembros del proyecto.

Recetas de encargo: `atlas_playbooks`, `atlas_playbook_from_project`, `atlas_playbook_save`, `atlas_playbook_remove` y `atlas_playbook_start`. Encargos en curso: `atlas_runs`, `atlas_run`, `atlas_run_step_done` y `atlas_run_remove`. `atlas_run` dice el paso siguiente, con las rutas de sus entradas y la carpeta de su salida. La dirección `hoard://atlas/run/{id}` abre el encargo.

`atlas_project_attention` devuelve archivos ausentes y resultados reutilizables afectados por archivos ausentes o por diferencias entre las revisiones guardadas y las registradas. Los resultados incluyen la URI, la huella registrada en el resultado y la dirección directa de cada revisión de origen y de salida. Para volver a calcular los hashes de un resultado se usa `atlas_derived_lookup`.

## Anclas multimodales

Un ancla es un identificador estable que apunta a un lugar exacto de una revisión
de un archivo registrado, para que Faustus u otro Hoard pueda saltar allí.

* Herramientas MCP/REST: `atlas_anchor_create`, `atlas_anchor_get`, `atlas_anchor_list`, `atlas_anchor_resolve`, `atlas_anchor_comment`.
* Tipos: `text`, `cell` (csv/xlsx), `pdf` (página + rectángulo normalizado), `image`, `time`, `mesh` (GLB, glTF, OBJ y STL) y `code` (Python por `ast`, otros por heurística).
* Cada ancla guarda el hash y el número de la revisión en que se creó, una etiqueta, un comentario opcional y una instantánea del contenido.
* Al registrarse o refrescarse una revisión nueva, cada ancla se vuelve a resolver y queda `intact`, `moved`, `changed` o `lost` para esa revisión. La historia nunca se reescribe: un comentario hecho en la revisión 1 sigue en la revisión 1 e indica qué pasó en la 2.
* `atlas_anchor_resolve` devuelve el bloque `open` (ruta, URI, revisión, página/rectángulo, tiempo, celda, líneas del símbolo, nodo de malla, `viewable`, `fragment`).
* Para saltar a un lugar, llama a `atlas_anchor_resolve` y usa `open.path` y sus coordenadas cuando `open.viewable` sea verdadero. Si `anchor.stale` es verdadero, vuelve a resolver para comprobar la ubicación en la revisión actual.
* Interfaz: pestaña **Anclas / Anchors** del proyecto. Sus controles se muestran en inglés si el navegador usa ese idioma y en castellano en los demás casos.
* Límites: no se guardan copias de revisiones antiguas; archivos de más de 64 MiB sin anclas de texto/celdas/PDF/malla/código; PDF con texto requiere `pypdf`; no se detectan renombrados de nodos ni símbolos (se informan como `lost`).
* El catálogo de servicios de Hoard Link incluido en el repositorio enumera las cinco herramientas de anclas en el servicio `storage`.

Documentación: `docs/ANCHORS.es.md` y `docs/ANCHORS.md`.

## Relacionado en la familia

* Al final de la vista de un proyecto, lo que saben de él las demás apps (por la memoria central), agrupado por app y con enlace al sitio exacto.
* A la memoria va el nombre del proyecto y unas pocas palabras de su objetivo, en la esfera del proyecto; la página solo manda la URI `hoard://atlas/project/<id>`.
* Rutas `GET /api/family/related`, `/api/family/related/open` (con sesión o token) y `/api/family/related.js` (pública). Código: `atlas_hoard/family_related.py`.
* Si la memoria no responde en 1,5 s, aviso breve con **Reintentar**.
* Ficha de archivo: también lleva el panel, preguntado con `hoard://atlas/file/<id>` (título, nombre de fichero y nombre del proyecto; nunca el contenido), en la esfera del proyecto.
* Abrir por URI: `x-family.open` resuelve proyectos, archivos, anclas y resultados derivados. `GET /api/locate?kind=&id=` devuelve los identificadores de la ubicación. Si se configura `ATLAS_KNOWLEDGE_BACKEND=shadow`, Atlas compara en segundo plano las direcciones devueltas por una búsqueda local de archivos de un proyecto activo.

## Pruebas de desarrollo

Desde la raíz del repositorio, instala las dependencias de prueba con `python -m pip install ".[test]"` y ejecuta `python -m pytest`. Si el entorno se creó sin pip, ejecuta primero `python -m ensurepip`. La suite completa usa también Node.js para ejecutar las pruebas de la interfaz.

## Skills para los agentes

El bloque `skills` de `faustus-plugin.json` solicita `shared-project-files`, `revision-aware-media` y `verification-loop`. Si hay skills disponibles junto a los metadatos de Atlas, el puente MCP por stdio las anuncia al conectar y ofrece indicaciones y las herramientas `skills_list`, `skill_read`, `skills_library` y `skills_assign`.

## Memoria central

`atlas_memory_status` consulta una referencia por su URI de Atlas. `atlas_memory_publish` publica el título, la dirección y el ámbito de un proyecto, de un archivo registrado con `file_id` o de un ancla con `anchor_id`. Si ya hay ficha, conserva la entrada existente. Si la escritura se queda en la cola del cliente, devuelve el estado `pending`.

## Fuentes de estudio

`atlas_file_dataset_send_revision` conserva la revisión y envía a Nightingale `dataset_from_revision` con el sobre v1. Acepta `row_key`, `columns` con tipos y unidades, y un `flow_id` opcional. Reutiliza el identificador de la entrega al repetir los mismos datos, guarda los resultados confirmados y devuelve su enlace en `atlas_file_revision`.

`atlas_file_dataset_create` recibe un archivo tabular registrado. Nightingale lee su ruta original, crea los conjuntos y devuelve sus direcciones. Atlas guarda cada dirección en la ficha del archivo de origen y como referencia del proyecto. `atlas_file_dataset_list` recupera los conjuntos de esa ficha. `atlas_file_dataset_publish` publica la relación `derived_from` del conjunto hacia el archivo y registra en la memoria las fichas que falten.

`atlas_reference_set_study_send` envía en un solo encargo los pasajes anclados de las revisiones guardadas, en el orden del conjunto. `atlas_reference_set_study_passages` devuelve cuántos pasajes hay y los recibos que permite abrir el cuaderno desde el conjunto.

`atlas_study_passages_send` envía a Hypatia `study_import_passages` con las anclas de texto elegidas en orden, sus revisiones y el cuaderno de destino. `atlas_file_study_passages` recupera los pasajes y los cuadernos confirmados. Si se indica `revision`, devuelve los de esa huella. `atlas_study_notebooks` usa las asignaturas de Hypatia. Si el catálogo publica solo el identificador de una asignatura, el envío referencia su cuaderno actual.

`atlas_study_source_add` registra un archivo como fuente de una asignatura de Hypatia. Envía la ruta original al cuaderno y solicita el alta sin esperar a la indexación. La ficha de Atlas conserva su URI.

## Tarjetas de estudio

`atlas_study_card_create` toma una asignatura, una pregunta y una respuesta. Crea la tarjeta en Hypatia con la dirección de origen del proyecto, archivo o ancla indicados. Desde la interfaz se puede elegir el proyecto o un archivo registrado.

## Enlaces de la familia

`atlas_family_search` busca en la memoria central en el ámbito del proyecto. Devuelve dirección, localizador, título y extracto. Si hay más resultados, usa `next_offset` para avanzar. En el navegador cada resultado se puede abrir o guardar en el proyecto.

`atlas_family_reference_save` asocia una dirección de familia al proyecto y conserva su fragmento. `atlas_family_references` lista los enlaces y `atlas_family_reference_remove` quita una referencia guardada. La interfaz abre el destino con el enlace común de la familia. Desde «Relacionado» puedes guardar una sugerencia con el mismo título y localizador que devolvió la memoria.

`atlas_family_reference_publish` publica una relación entre el proyecto y la dirección de familia. Crea la ficha del proyecto en la memoria si falta e incluye el localizador en la etiqueta de destino. Conserva la dirección exacta en Atlas.

- `atlas_hoard/family_links.py`: `answer_get` / `answer_post` / `script` para `GET`/`POST /api/family/open`, `/api/family/open/describe` (detrás de la sesión y del mismo origen) y `/api/family/uri-links.js` (público). La página enlaza `#main` una vez; los datos de la ficha de archivo llevan `data-hoard-links="off"`.
- Relacionado: un proyecto o archivo desconocido o ajeno responde `declined` (HTTP 200) en vez de 404.
