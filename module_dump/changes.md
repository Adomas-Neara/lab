# SEPD Ground Clearance Tidy-up

Field: Result

Comparing VM1 and VM2 Internal viewing templates.<br><br>The ground plane port needs about 50 field additions in two modules, `ground_clearance` and `panels`. The ground plane logic does not depend on any road field, so you can leave out all road clearance and road plane work. This also drops three earlier blockers: B2 (`dt_road_lines`), B3 (`global_schema`) and the `customer_data` changes.

Add the fields one by one. Don't copy whole files from swift-bee, because the same files also contain the road changes.

All lists below come from the earlier diffs. I haven't built or analyzed the ground-only port yet.

## 1. `ground_clearance` module

| \# | Type | Add | Purpose |
| --- | --- | --- | --- |
| 1 | `Model` | `u_show_ground_plane`, `u_show_ground_plane_clearance_distance` (boolean properties) | Viz toggles that `SpanEnvironment` uses |
| 2 | `SpanStack` | `u_bay_ground_vertical_points` | Thin 0.2 m volume of ground points straight below the cables |
| 3 | `SpanStack_c_bay_sections` | `u_ground_vertical_points` | Those vertical ground points for each bay section |
| 4 | `SpanEnvironment_c_bay_sections` | `u_ground_clearance_vertical`, `u_measure_ground_plane`, `u_points_around_smallest_ground_plane`, `u_smallest_ground_plane_volume`, `u_smallest_vertical_ground_plane_volume`, `u_viz_plane` | Vertical clearance and plane fit for each bay section |
| 5 | `SpanEnvironment`: vertical clearance | `u_ground_vertical_points`, `u_ground_clearance_vertical`, `u_ground_vertical_clearance_delta`, `u_ground_clearance_vertical_violation` | Vertical clearance result and pass/fail |
| 6 | `SpanEnvironment`: ground plane | `u_smallest_bay_by_dist`, `u_smallest_ground_plane_10`, `u_points_around_closest_ground_point`, `u_viz_plane`, `u_ground_plane_distance`, `u_ground_plane_clearance_distance`, `u_ground_plane_clearance_delta`, `u_ground_clearance_plane_violation`, `u_ground_plane_lowest_coordinate` | Ground plane clearance result and pass/fail |
| 7 | `SpanEnvironment`: confidence checks | `u_invalid_cell_count`, `u_lidar_is_confident`, `u_local_ground_plane_z_diff`, `u_veg_points_above_closest_ground_point`, `u_vegetation_obstructing_ground_measurement`, `u_trust_the_ground_plane` | Decides whether to trust the plane result |
| 8 | `SpanEnvironment`: comparison and stats | `u_diff_plane_vs_vertical_distance`, `u_ground_plane_and_vertical_delta`, `u_avg_10_sections`, `u_expose_bay_sections_ground`, `u_exposed_bay_sections_ground_distances`, `u_std_dev_bay_sections_ground_distances` | Optional QA outputs |
| 9 | `SpanEnvironment`: viz | `u_viz_ground_plane`, `u_viz_ground_plane_clearance_distance` | Shows the plane and the plane distance |
| 10 | `Span` | `u_ground_clearance_vertical_survey`, `u_measure_to_nearest_pole`, `u_nearest_pole_number`, `u_measure_to_nearest_pole_3d`, `u_nearest_pole_number_3d` | Nearest pole to the lowest point. `u_nearest_pole_number` reads `pole_number` from the pole GIS properties; check that bold-bat's GIS data has it. |
| 11 | `Span_c_ground_clearance_environments` | `u_clearance_delta`, `u_vertical_clearance_lidar`, `u_ground_plane_distance_lidar`, `u_display_text_height_comparison_summary` | Text that the `panels` viz shows |
| 12 | `CustomPanel` (new type) | `u_ground_comparison_panel`, `u_span_info` from swift-bee, with 3 edits below | Ground Comparison side panel |

Edits to `CustomPanel` for bold-bat:

* Remove the rows "Road Plane Clearance Distance", "Road Plane Lowest Point" and "Show Road Plane Clearance".
* In the "Lidar Quality" row, use `selectedSpan.lidar_report~u_lidar_quality` in place of `global_schema~u_lidar_quality`. bold-bat doesn't have the `global_schema` field.
* Keep "Show Road Cross" and "Show Lowest Road Point". They use toggles bold-bat already has.

## 2. `panels` module

| \# | Type | Add |
| --- | --- | --- |
| 13 | `Model` | `u_show_vertical_clearance`, `u_show_ground_plane_clearance`, `u_show_nearest_pole` (boolean properties) |
| 14 | `ground_clearance-Span_c_ground_clearance_environments` | `u_viz_show_vertical_ground_clearance`, `u_viz_show_ground_plane_clearance`, `u_viz_nearest_pole`, `u_viz_nearest_pole_3d` |

## 3. Decisions to make

| \# | Item | Options |
| --- | --- | --- |
| D1 | Lidar point check in `SpanEnvironment_c_bay_sections`. Neither tab defines `u_minimum_lidar_points`. bold-bat still checks against it; swift-bee replaced the check with `>= 0`, which turns it off. The new `u_ground_clearance_vertical` follows the same check. | Define `u_minimum_lidar_points` on `Model` (recommended), or turn the check off to match swift-bee. Turning it off may change bold-bat's current 3D results. |
| D2 | swift-bee changed the bay label from `distance` to `vertical_distance`. | Optional, cosmetic only. |
| D3 | bold-bat's `global reports` report and `u_global_reports` field are already broken, which causes all 10 analyzer errors. | Not part of this port. You can fix it at the same time by setting `u_global_reports` to `""` as swift-bee does and deleting the report. |
| D4 | Speed: `u_invalid_cell_count` runs 25 point queries for each span environment. | Test on a large area of bold-bat before release. |

## 4. Not needed for this port

* **Road members and road clearance:** `Model.u_road_polygon_filtered`, the `SpanStack` road crossing fields, and `Span.u_find_road_lines`, `u_find_road_polygon`, `u_road_clearance_survey`. Also the `Span_c_find_road_lines` type and all changes to `u_road_clearance_lidar`, `u_motorway_clearance_lidar` and `u_road_clearance_delta`.
* **Road plane:** all road plane fields: `u_road_plane_*`, `u_viz_road_plane`, `u_trust_the_road_plane`, `u_local_road_plane_z_diff`, `u_points_around_closest_road_point`, `u_road_clearance_plane_violation`, `u_road_plane_and_direct_delta`. Also the `panels` toggle `u_show_road_plane_clearance` and the viz `u_viz_show_road_plane_clearance`.
* **`CableEnvironment_c_bay_sections`:** its swift-bee changes are road-related.
* **Other modules:** no changes to `customer_data`, `global_schema` or `qa`. Leave the `qa~` and `lidar_report~` references in `Span_c_ground_clearance_environments` as they are.
* **Placeholders:** skip `u_circuit_id` (its body is only `syntax_error: true`) and `u_ground_selection` (nothing uses it).

Field: Description

* We want to do a tidy-up of the SEPD ground clearance report, request:
  * "**ground report should now only look at plane measurements, 3D distance and Vertical distance hidden (so pushed to the end of the report). Ground and Road clearance violation should look at plane measurements**"
  * **Changes to be made in SEPD Ground Clearance Report:**
    1. Ground and Road clearance violation looks at plane measurement fields
    2. Ground and Road plane measurement fields added
    3. Current Ground and Road 3D distance fields to be pushed to the end (out of sight, but still visible if needed)
  * **Changes to be made to SEPD Terrain Panel:**
    1. Show Lowest Ground Point replaced with terrain plane viz
    2. Show Ground Clearance Distance replaced with terrain plane measurement 
    3. Show Lowest Road Point replaced with road plane viz
