"""Librería compartida de AndesCrédito.

Contiene la lógica que corre tanto en Databricks (jobs de ingesta) como en local
(tests, generadores). Nada de acá depende de Spark: eso vive en ``src/jobs`` y
``src/pipelines``.
"""

__version__ = "1.0.0"
