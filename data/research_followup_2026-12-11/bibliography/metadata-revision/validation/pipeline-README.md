# Библиография: датированные срезы и границы проверки

Счётчики относятся к указанным входным файлам. Генерация этой страницы не выполняет новую онлайн-проверку, чтение источников или человеческую оценку.

## registry-after-remediation

Дата среза: 2026-12-10T07:40:22.299019+00:00.
Коммит получения среза: `521876f6352503f22e0068b35a3ea98ee92d4189`; состояние: `working_tree_bytes`.
Коммит, в котором сохранены байты: `отдельно не указан`.
Охват: `current_canonical_registry_bytes`.

| Показатель | Значение | Единица |
| --- | ---: | --- |
| concepts | 581 | concept |
| reference_records | 613 | bibliographic_record |
| normalized_dois | 526 | doi |
| thematic_pairs | 7329 | concept_reference_pair |
| passage_attributions | 126 | attribution_row |
| located_pairs | 118 | concept_reference_pair |
| pairs_without_passage | 7211 | concept_reference_pair |
| located_pair_percent | 1.610042 | percent |
| reference_ids_with_passages | 24 | bibliographic_reference_id |
| source_representations_with_passages | 27 | url_and_locator_kind |
| unique_source_locations | 84 | source_location |
| unique_pdf_pages | 71 | source_location |
| unique_html_sections | 11 | source_location |
| unique_jats_tables | 2 | source_location |
| passages_by_method:ai_assisted_source_review | 126 | attribution_row |
| independent_human_reviews_established_by_generation | 0 | review_event |
| independent_work_count | не установлено | independent_work |

Привязки входов:

- `data/catalog.json`: SHA-256 `1cc9a727062484d437459d44074057a79dc2fe7dc9095aa617ded4ac8074422b`.
- `data/references.json`: SHA-256 `b08644fc84f02e9d3b24cc42f52c4f54afe7aa75df96a74b9fe8aa16899f7152`.
- `data/page_attributions.json`: SHA-256 `6511e2f188b198b4e8d8351796e82a6616dae22111840c48c47869fd6b33a2fc`.

## frozen-06dec

Дата среза: не зафиксирована.
Коммит получения среза: `не зафиксирован`; состояние: `archived_report_bytes`.
Коммит, в котором сохранены байты: `521876f6352503f22e0068b35a3ea98ee92d4189`.
Охват: `canonical_discovery_historical_union`.

| Показатель | Значение | Единица |
| --- | ---: | --- |
| all_findings | 2511 | metadata_finding |
| open_findings | 894 | metadata_finding |
| open_contradictions | 22 | metadata_finding |
| stale_resolution_findings | 0 | metadata_finding |
| findings_by_status:documented_variant | 1588 | metadata_finding |
| findings_by_status:resolved | 29 | metadata_finding |
| findings_by_status:unresolved | 894 | metadata_finding |
| open_by_field:author | 730 | metadata_finding |
| open_by_field:doi | 142 | metadata_finding |
| open_by_field:title | 5 | metadata_finding |
| open_by_field:type | 2 | metadata_finding |
| open_by_field:year | 15 | metadata_finding |
| open_by_classification:conflict | 22 | metadata_finding |
| open_by_classification:identity_review | 142 | metadata_finding |
| open_by_classification:possible_variant | 730 | metadata_finding |
| open_findings:canonical_subject | 193 | metadata_finding |
| open_contradictions:canonical_subject | 9 | metadata_finding |
| open_findings:discovered_subject_outside_canonical | 559 | metadata_finding |
| open_contradictions:discovered_subject_outside_canonical | 13 | metadata_finding |
| open_findings:historical_or_other_subject | 142 | metadata_finding |
| open_contradictions:historical_or_other_subject | 0 | metadata_finding |
| open_with_observation_kind:canonical_record | 193 | metadata_finding |
| open_with_observation_kind:crossref_snapshot | 147 | metadata_finding |
| open_with_observation_kind:discovery_provider | 752 | metadata_finding |
| open_with_observation_kind:reviewed_publisher_metadata | 11 | metadata_finding |
| input_errors | 0 | input_error |

Привязки входов:

- `data/source_review_2026-12-06/metadata-report.json.gz`: SHA-256 `20add53642ddf207f2d294806add56a6ceb25d4ae719403aebf10e58c4537d54`.

Группы субъектов canonical / discovery / historical-or-other взаимоисключающие. Признаки происхождения наблюдений пересекаются; их нельзя складывать.

## ci-10dec

Дата среза: 2026-12-10T06:24:43Z.
Коммит получения среза: `521876f6352503f22e0068b35a3ea98ee92d4189`; состояние: `archived_ci_artifact`.
Коммит, в котором сохранены байты: `отдельно не указан`.
Охват: `canonical_discovery_historical_union`.

| Показатель | Значение | Единица |
| --- | ---: | --- |
| all_findings | 2516 | metadata_finding |
| open_findings | 913 | metadata_finding |
| open_contradictions | 22 | metadata_finding |
| stale_resolution_findings | 0 | metadata_finding |
| findings_by_status:documented_variant | 1574 | metadata_finding |
| findings_by_status:resolved | 29 | metadata_finding |
| findings_by_status:unresolved | 913 | metadata_finding |
| open_by_field:author | 751 | metadata_finding |
| open_by_field:doi | 141 | metadata_finding |
| open_by_field:title | 5 | metadata_finding |
| open_by_field:type | 2 | metadata_finding |
| open_by_field:year | 14 | metadata_finding |
| open_by_classification:conflict | 22 | metadata_finding |
| open_by_classification:identity_review | 141 | metadata_finding |
| open_by_classification:possible_variant | 750 | metadata_finding |
| open_findings:canonical_subject | 191 | metadata_finding |
| open_contradictions:canonical_subject | 8 | metadata_finding |
| open_findings:discovered_subject_outside_canonical | 581 | metadata_finding |
| open_contradictions:discovered_subject_outside_canonical | 14 | metadata_finding |
| open_findings:historical_or_other_subject | 141 | metadata_finding |
| open_contradictions:historical_or_other_subject | 0 | metadata_finding |
| open_with_observation_kind:canonical_record | 191 | metadata_finding |
| open_with_observation_kind:crossref_snapshot | 145 | metadata_finding |
| open_with_observation_kind:discovery_provider | 772 | metadata_finding |
| open_with_observation_kind:reviewed_publisher_metadata | 11 | metadata_finding |
| input_errors | 0 | input_error |

Привязки входов:

- `data/bibliography_remediation_2026-12-10/baseline/metadata-conflicts.json.gz`: SHA-256 `ffba8364e314121ba4f5503bad38e1410207c7420020ef3b4f23fd8a9772f091`.

Группы субъектов canonical / discovery / historical-or-other взаимоисключающие. Признаки происхождения наблюдений пересекаются; их нельзя складывать.

## remediated-10dec

Дата среза: 2026-12-10T07:40:22.299019+00:00.
Коммит получения среза: `521876f6352503f22e0068b35a3ea98ee92d4189`; состояние: `working_tree_bytes`.
Коммит, в котором сохранены байты: `отдельно не указан`.
Охват: `canonical_discovery_historical_union`.

| Показатель | Значение | Единица |
| --- | ---: | --- |
| all_findings | 2516 | metadata_finding |
| open_findings | 734 | metadata_finding |
| open_contradictions | 1 | metadata_finding |
| stale_resolution_findings | 0 | metadata_finding |
| findings_by_status:documented_variant | 1574 | metadata_finding |
| findings_by_status:resolved | 208 | metadata_finding |
| findings_by_status:unresolved | 734 | metadata_finding |
| open_by_field:author | 663 | metadata_finding |
| open_by_field:doi | 69 | metadata_finding |
| open_by_field:title | 1 | metadata_finding |
| open_by_field:type | 1 | metadata_finding |
| open_by_classification:conflict | 1 | metadata_finding |
| open_by_classification:identity_review | 69 | metadata_finding |
| open_by_classification:possible_variant | 664 | metadata_finding |
| open_findings:canonical_subject | 154 | metadata_finding |
| open_contradictions:canonical_subject | 0 | metadata_finding |
| open_findings:discovered_subject_outside_canonical | 511 | metadata_finding |
| open_contradictions:discovered_subject_outside_canonical | 1 | metadata_finding |
| open_findings:historical_or_other_subject | 69 | metadata_finding |
| open_contradictions:historical_or_other_subject | 0 | metadata_finding |
| open_with_observation_kind:canonical_record | 154 | metadata_finding |
| open_with_observation_kind:crossref_snapshot | 119 | metadata_finding |
| open_with_observation_kind:discovery_provider | 665 | metadata_finding |
| open_with_observation_kind:reviewed_publisher_metadata | 5 | metadata_finding |
| input_errors | 0 | input_error |

Привязки входов:

- `data/bibliography_remediation_2026-12-10/metadata/after.json.gz`: SHA-256 `617b5abac8be392d86249ea917aab7ae2b4af46b33d5946e5690a1d36e5cb282`.

Группы субъектов canonical / discovery / historical-or-other взаимоисключающие. Признаки происхождения наблюдений пересекаются; их нельзя складывать.

## live-remediated-2026-12-11T17:05:56.609164+00:00

Дата среза: 2026-12-11T17:05:56.609164+00:00.
Коммит получения среза: `0cd224992f24c0ff30ab92be6607e4033676ba7a`; состояние: `working_tree_bytes`.
Коммит, в котором сохранены байты: `отдельно не указан`.
Охват: `canonical_discovery_historical_union`.

| Показатель | Значение | Единица |
| --- | ---: | --- |
| all_findings | 2516 | metadata_finding |
| open_findings | 734 | metadata_finding |
| open_contradictions | 3 | metadata_finding |
| stale_resolution_findings | 0 | metadata_finding |
| findings_by_status:documented_variant | 1584 | metadata_finding |
| findings_by_status:resolved | 198 | metadata_finding |
| findings_by_status:unresolved | 734 | metadata_finding |
| open_by_field:author | 661 | metadata_finding |
| open_by_field:doi | 69 | metadata_finding |
| open_by_field:title | 1 | metadata_finding |
| open_by_field:type | 1 | metadata_finding |
| open_by_field:year | 2 | metadata_finding |
| open_by_classification:conflict | 3 | metadata_finding |
| open_by_classification:identity_review | 69 | metadata_finding |
| open_by_classification:possible_variant | 662 | metadata_finding |
| open_findings:canonical_subject | 155 | metadata_finding |
| open_contradictions:canonical_subject | 0 | metadata_finding |
| open_findings:discovered_subject_outside_canonical | 510 | metadata_finding |
| open_contradictions:discovered_subject_outside_canonical | 3 | metadata_finding |
| open_findings:historical_or_other_subject | 69 | metadata_finding |
| open_contradictions:historical_or_other_subject | 0 | metadata_finding |
| open_with_observation_kind:canonical_record | 155 | metadata_finding |
| open_with_observation_kind:crossref_snapshot | 120 | metadata_finding |
| open_with_observation_kind:discovery_provider | 665 | metadata_finding |
| open_with_observation_kind:reviewed_publisher_metadata | 4 | metadata_finding |
| input_errors | 0 | input_error |

Привязки входов:

- `build/live-metadata-revisions/pipeline-final/metadata-after.json`: SHA-256 `f06af6a9fef3da13141d1e06d32a54ab17b9986eed0aecb7401b595980d42a7e`.

Группы субъектов canonical / discovery / historical-or-other взаимоисключающие. Признаки происхождения наблюдений пересекаются; их нельзя складывать.

## historical-ci-93-checks

Дата среза: 2026-12-10T06:24:43Z.
Коммит получения среза: `521876f6352503f22e0068b35a3ea98ee92d4189`; состояние: `archived_ci_artifact`.
Коммит, в котором сохранены байты: `отдельно не указан`.
Охват: `saved_machine_checks_of_previously_attributed_passages`.

| Показатель | Значение | Единица |
| --- | ---: | --- |
| checked_reviews | 93 | attribution_check |
| matched_count | 93 | attribution_check |
| blocked_count | 0 | attribution_check |
| unique_source_representations | 12 | url_and_locator_kind |
| reference_ids_in_checks | 12 | bibliographic_reference_id |
| new_passage_reviews | 0 | review_event |
| scientific_claims_approved | 0 | scientific_claim |
| checks_by_status:matched_page_excerpt | 89 | attribution_check |
| checks_by_status:matched_section_excerpt | 2 | attribution_check |
| checks_by_status:matched_table_excerpt | 2 | attribution_check |

Привязки входов:

- `data/bibliography_remediation_2026-12-10/baseline/page-source-checks.json.gz`: SHA-256 `cb9806e914d143378404b821151e099d0af8ff386cff97b583ca49a8274f657c`.

Отпечаток проверенного набора: `5ef48998771aa15d1996656d449dfdd014dbfd2605fce7728ce99c355f8777b7`.
Успех этого запуска не переносится на новые или изменённые атрибуции. Совпадение текста не подтверждает смысл, независимость рецензента или научную достоверность.

## new-33-independent-network-recheck

Дата среза: 2026-12-10T07:29:05.184921+00:00.
Коммит получения среза: `521876f6352503f22e0068b35a3ea98ee92d4189`; состояние: `working_tree_bytes`.
Коммит, в котором сохранены байты: `отдельно не указан`.
Охват: `33_new_AI_attributions_15_fresh_HTTPS_downloads`.

| Показатель | Значение | Единица |
| --- | ---: | --- |
| checked_reviews | 33 | attribution_check |
| matched_count | 33 | attribution_check |
| blocked_count | 0 | attribution_check |
| unique_source_representations | 15 | url_and_locator_kind |
| reference_ids_in_checks | 12 | bibliographic_reference_id |
| new_passage_reviews | 0 | review_event |
| scientific_claims_approved | 0 | scientific_claim |
| checks_by_status:matched_page_excerpt | 24 | attribution_check |
| checks_by_status:matched_section_excerpt | 9 | attribution_check |

Привязки входов:

- `data/bibliography_remediation_2026-12-10/source_checks/new-source-recheck/report.json`: SHA-256 `bf091fb809dbdad2711e2072dab1c5582b26df0032ab583c201e4584ddd0b357`.

Отпечаток проверенного набора: `db8295e4dc7839b8d83d5e68e5baaacd9af9199b380b618f98024caa9cd59665`.
Успех этого запуска не переносится на новые или изменённые атрибуции. Совпадение текста не подтверждает смысл, независимость рецензента или научную достоверность.

## current-126-initial-run-preserved

Дата среза: 2026-12-10T07:31:58.449995+00:00.
Коммит получения среза: `521876f6352503f22e0068b35a3ea98ee92d4189`; состояние: `working_tree_bytes`.
Коммит, в котором сохранены байты: `отдельно не указан`.
Охват: `126_current_attributions_initial_run_124_matched_2_timeouts`.

| Показатель | Значение | Единица |
| --- | ---: | --- |
| checked_reviews | 126 | attribution_check |
| matched_count | 124 | attribution_check |
| blocked_count | 2 | attribution_check |
| unique_source_representations | 27 | url_and_locator_kind |
| reference_ids_in_checks | 24 | bibliographic_reference_id |
| new_passage_reviews | 0 | review_event |
| scientific_claims_approved | 0 | scientific_claim |
| checks_by_status:blocked | 2 | attribution_check |
| checks_by_status:matched_page_excerpt | 113 | attribution_check |
| checks_by_status:matched_section_excerpt | 11 | attribution_check |

Привязки входов:

- `data/bibliography_remediation_2026-12-10/source_checks/all-source-checks/report.json`: SHA-256 `f487e0d92d5019696d055849df6520e4eb50ea3e749b85e93f85a098579c4ef3`.

Отпечаток проверенного набора: `4b8802be2730b4f337d9cee3c6b515c3cc10c7cdad6d1cc5f0342f17a5b56970`.
Успех этого запуска не переносится на новые или изменённые атрибуции. Совпадение текста не подтверждает смысл, независимость рецензента или научную достоверность.

## targeted-2-timeout-retry

Дата среза: 2026-12-10T07:33:41.908721+00:00.
Коммит получения среза: `521876f6352503f22e0068b35a3ea98ee92d4189`; состояние: `working_tree_bytes`.
Коммит, в котором сохранены байты: `отдельно не указан`.
Охват: `only_2_previously_timed_out_JATS_attributions_60_second_timeout`.

| Показатель | Значение | Единица |
| --- | ---: | --- |
| checked_reviews | 2 | attribution_check |
| matched_count | 2 | attribution_check |
| blocked_count | 0 | attribution_check |
| unique_source_representations | 1 | url_and_locator_kind |
| reference_ids_in_checks | 1 | bibliographic_reference_id |
| new_passage_reviews | 0 | review_event |
| scientific_claims_approved | 0 | scientific_claim |
| checks_by_status:matched_table_excerpt | 2 | attribution_check |

Привязки входов:

- `data/bibliography_remediation_2026-12-10/source_checks/all-source-checks/timeout-retry-report.json`: SHA-256 `804b193056f2abfcc57652b74ee0b9799f7e45a86380d5d60f017143635b2bf9`.

Отпечаток проверенного набора: `71c7f7c725ec449f456165c842e7d102796ce4a72bbfec21d7b0b722850fe36f`.
Успех этого запуска не переносится на новые или изменённые атрибуции. Совпадение текста не подтверждает смысл, независимость рецензента или научную достоверность.

## Сопоставление frozen-06dec → ci-10dec

Сопоставлены стабильные идентификаторы замечаний. Исчезнувшая запись не засчитывается как разрешённая.

- added_findings: 94.
- removed_findings: 89.
- shared_findings: 2422.
- changed_shared_findings: 24.
- explicitly_resolved_shared_findings: 0.

## Сопоставление ci-10dec → remediated-10dec

Сопоставлены стабильные идентификаторы замечаний. Исчезнувшая запись не засчитывается как разрешённая.

- added_findings: 0.
- removed_findings: 0.
- shared_findings: 2516.
- changed_shared_findings: 179.
- explicitly_resolved_shared_findings: 179.

## Сопоставление ci-10dec → live-remediated-2026-12-11T17:05:56.609164+00:00

Сопоставлены стабильные идентификаторы замечаний. Исчезнувшая запись не засчитывается как разрешённая.

- added_findings: 78.
- removed_findings: 78.
- shared_findings: 2438.
- changed_shared_findings: 178.
- explicitly_resolved_shared_findings: 170.

Точные идентификаторы, переходы статусов и происхождение каждого счётчика сохранены в `status.json`.
