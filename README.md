# Household Economic Analysis (HEA)

The HEA Warehouse manages HEA Baseline data.

## Producing the Entity-Relationship Diagrams

You can generate the entity-relationship diagrams for the application,
using commands like:

```
./manage.py graph_models \
--dot \
--settings=hea.settings.base \
--verbosity=0 \
--theme erd \
--verbose-names \
--disable-sort-fields \
--hide-relations-from-fields \
--disable-abstract-fields \
--output ./erd.puml \
baseline
```

This produces a .puml file that can be rendered using a PlantUML
server, either within your IDE or using a service like http://www.plantuml.com/.

## Pipeline Status

The Pipeline Status page (`/<lang>/viz/pipeline-status/`, linked from the Pipelines section of the
admin sidebar) shows, for every partition of each monitored Dagster pipeline, whether it is complete and,
if not, which asset failed first and why. It links to the Dagster UI to re-run a partition. It requires
the `common.access_dagster_ui` permission, and the `pipeline_status_sensor` must be on in Dagster.

See [docs/pipeline_status.md](docs/pipeline_status.md) for how to monitor a pipeline, how the page works,
what each part of it shows, and troubleshooting.

## BSS Viewer

The BSS Viewer (`/<lang>/viz/bss-viewer/`, linked from the Pipelines section of the admin sidebar and from
the partition section of the BSS import Pipeline Status page) shows a worksheet from a baseline's BSS as a
grid with Excel row numbers and column letters, to help diagnose pipeline failures. It requires the
`common.access_dagster_ui` permission.

Select a baseline by its `bss_instances` partition key, then switch between:

- the *Original* file, i.e. the BSS uploaded to the Livelihood Zone Baseline, and the *Corrected* file, i.e.
  the latest materialization of the `corrected_files` asset;
- the *Values* saved in the file and the *Formulas*, which shows the formula instead of the value for cells
  that have one.

The URL contains the selected baseline, file, worksheet and display, so it can be shared. The corrected file
only contains formulas if the BSS has no corrections, because `corrected_files` saves the calculated values
when it applies corrections. Only `.xlsx` and `.xlsm` files can be displayed.

## BSS Viewer

The BSS Viewer (`/<lang>/viz/bss-viewer/`, linked from the Pipelines section of the admin sidebar and from
each BSS import partition page) shows a worksheet from a baseline's BSS as a grid with Excel row numbers and
column letters, to help diagnose pipeline failures. It requires the `common.access_dagster_ui` permission.

Select a baseline by its `bss_instances` partition key, then switch between:

- the *Original* file, i.e. the BSS uploaded to the Livelihood Zone Baseline, and the *Corrected* file, i.e.
  the latest materialization of the `corrected_files` asset;
- the *Values* saved in the file and the *Formulas*, which shows the formula instead of the value for cells
  that have one.

The URL contains the selected baseline, file, worksheet and display, so it can be shared. The corrected file
only contains formulas if the BSS has no corrections, because `corrected_files` saves the calculated values
when it applies corrections. Only `.xlsx` and `.xlsm` files can be displayed.

On the WB, Data, Data2 and Data3 worksheets, column A and the wealth group rows 3:5 are frozen, and on the
Summ and Exp factors worksheets column A and the wealth group row 4 are frozen, so the label and wealth group
of each cell stay visible while scrolling. *Go to cell* scrolls to and outlines a cell reference such as
`B12` or `$B$12` in the current worksheet; the browser's find in page searches the cells.

On the Data, Data2 and Data3 worksheets, hovering over a dotted-underlined label in column A shows how the
pipeline recognized it: the ActivityLabel status or regular expression template, and the attributes it set.
These row sources come from the latest materialization of the `livelihood_activity_instances`,
`other_cash_income_instances` or `wild_foods_instances` asset, so rows that the pipeline didn't use have none.

## Debugging inside Docker Containers

The `LAUNCHER` environment sets a wrapper program around the Python process
(`gunicorn`, `dagster-daemon`, `dagster-webserver`). This can be used to
enable a debugger inside Docker Containers:

1. Set `LAUNCHER="python3 -m debugpy --listen 0.0.0.0:5678"` in `.env`
2. Create Launch Configurations in Visual Studio Code like:

```json
			{
				"name": "Python: Attach to app (Docker Container)",
				"type": "debugpy",
				"request": "attach",
				"connect": {
					"host": "localhost",
					"port": 5678
				},
				"pathMappings": [
					{
						"localRoot": "${workspaceFolder:hea}",
						"remoteRoot": "/usr/src/app"
					}
				],
				"django": true,
				"justMyCode": false
			},
			{
				"name": "Python: Attach to dagster-daemon (Docker Container)",
				"type": "debugpy",
				"request": "attach",
				"connect": {
					"host": "localhost",
					"port": 5680
				},
				"pathMappings": [
					{
						"localRoot": "${workspaceFolder:hea}",
						"remoteRoot": "/usr/src/app"
					}
				],
				"django": true,
				"justMyCode": false
			}
```

3. Start the Docker containers as normal, and then use the Run and Debug
pane in Visual Studio code to launch the configuration that attaches to
the desired server.