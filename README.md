# Pipeline DevSecOps con análisis automático de calidad de código

## 1. Descripción del proyecto

Proyecto desarrollado en el marco de las prácticas comunitarias de Ingeniería en Telemática, orientado a implementar un entorno de integración, validación y despliegue de software mediante prácticas DevOps y DevSecOps.

Como aplicación principal se desarrolló una **Mesa de Ayuda TIC**, destinada a gestionar solicitudes de soporte técnico mediante una aplicación web con diferentes roles de usuario y seguimiento de tickets.

El proyecto integra herramientas de control de versiones, pruebas automatizadas, análisis de calidad de código, integración continua, despliegue y automatización de procesos.

## 2. Objetivos

- Implementar una aplicación web para la gestión de solicitudes de soporte TIC.
- Aplicar control de versiones y colaboración mediante Git y GitHub.
- Automatizar pruebas y validaciones del código.
- Integrar análisis estático de calidad y controles de seguridad.
- Implementar procesos CI/CD mediante GitHub Actions y Azure DevOps.
- Incorporar automatización de eventos mediante n8n.

## 3. Aplicación desarrollada: Mesa de Ayuda TIC

La aplicación permite gestionar solicitudes de soporte técnico y realizar seguimiento de su atención.

### Funcionalidades principales

- Autenticación de usuarios.
- Gestión de roles: administrador, técnico y solicitante.
- Registro de solicitudes de soporte.
- Clasificación por categoría y prioridad.
- Asignación de responsables.
- Seguimiento de estados: abierto, asignado, en proceso, resuelto y cerrado.
- Historial de cambios de las solicitudes.
- Panel administrativo y visualización de solicitudes.

### Tecnologías utilizadas

- Python y FastAPI.
- HTML, CSS y Bootstrap.
- SQLAlchemy.
- SQLite para desarrollo local.
- PostgreSQL mediante Neon para el entorno desplegado.
- Render para alojamiento de la aplicación.

## 4. Arquitectura de integración DevSecOps

El flujo de trabajo implementado integra los siguientes componentes:

1. **Git:** control de versiones del código fuente.
2. **GitHub:** alojamiento del repositorio y gestión de ramas y Pull Requests.
3. **GitHub Actions:** automatización de pruebas y validaciones.
4. **SonarCloud:** análisis estático de calidad de código y evaluación del Quality Gate.
5. **Azure DevOps:** integración continua, ejecución de pipeline y publicación de artefactos.
6. **Render:** despliegue de la aplicación web.
7. **n8n:** automatización y validación de eventos generados por la Mesa de Ayuda TIC.

### Flujo general

`Desarrollo → Git → GitHub → GitHub Actions → SonarCloud → Azure DevOps → Despliegue`

La automatización mediante n8n complementa el flujo a través del procesamiento de eventos de las solicitudes de soporte.

## 5. Resultados de validación

Durante las pruebas del laboratorio se obtuvieron los siguientes resultados documentados:

| Componente | Resultado registrado |
|---|---|
| GitHub Actions | 25 pruebas satisfactorias |
| Cobertura en GitHub Actions | 90,95 % |
| SonarCloud | Quality Gate aprobado |
| Azure DevOps | Pipeline ejecutado satisfactoriamente |
| Pruebas en Azure DevOps | 100 % satisfactorias |
| Cobertura en Azure DevOps | 91,51 % |
| Artefactos | 2 artefactos publicados |
| n8n | Ejecuciones satisfactorias del flujo de eventos |

Los resultados corresponden a las ejecuciones de validación realizadas durante el desarrollo del proyecto.

## 6. Servicios y recursos del proyecto

| Recurso | Enlace |
|---|---|
| Repositorio GitHub | https://github.com/JorgeCoro30/devops-quality-lab |
| Mesa de Ayuda TIC | https://mesa-ayuda-tic-4gaq.onrender.com |
| Proyecto Azure DevOps | https://dev.azure.com/JAGUARCODESECURITY/DevOps-Quality-Lab |

El flujo de n8n se encuentra desplegado como servicio complementario. Su disponibilidad puede verse afectada por las limitaciones de recursos del plan gratuito de alojamiento.

## 7. Estructura del repositorio

El repositorio contiene el código fuente de la aplicación, los recursos de configuración del laboratorio, las pruebas automatizadas y los archivos relacionados con los procesos de integración y despliegue.

Los archivos de configuración de cada herramienta permiten revisar cómo se implementaron los procesos de validación y automatización.

## 8. Consideraciones de ejecución

Para ejecutar el proyecto en un entorno local se requiere:

- Python.
- Git.
- Instalación de las dependencias indicadas en el archivo de requisitos del proyecto.
- Configuración de las variables de entorno necesarias.
- Una base de datos compatible con la configuración de la aplicación.

Las credenciales y variables sensibles deben configurarse de manera local o mediante los gestores de secretos correspondientes. No deben publicarse en el repositorio.

## 9. Alcance del laboratorio

Este proyecto constituye un laboratorio práctico de integración de herramientas DevOps y DevSecOps, en el que se demuestra la relación entre el desarrollo de una aplicación, el control de versiones, las pruebas automatizadas, el análisis de calidad, la integración continua, el despliegue y la automatización de procesos.

**Proyecto académico – Ingeniería en Telemática**  
**Prácticas comunitarias – JAGUARCODESECURITY**
