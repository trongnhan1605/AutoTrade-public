from application.chart.handlers import ChartRouteHandler


def test_collect_extrema_indices_from_details_ignores_invalid_items():
    details = {
        'peaks': [{'idx': 2}, {'idx': '4'}, {'idx': -1}, {'idx': None}, {}],
        'bottoms': [{'idx': 1}],
        'sh': [{'idx': 'bad'}, {'idx': 7}],
        'sl': None,
    }

    assert ChartRouteHandler._collect_extrema_indices_from_details(details) == (
        [2, 4],
        [1],
        [7],
        [],
    )
