import math
import pytest

from tinnitus_acr.erb import (erb_n, erb_width, plan_tones, rd_erb, interpolate_audiogram,
                              ORIGINAL_RATIOS)


def test_erb_formula_matches_paper():
    # Eq. 5: ERB_N = 24.7 (0.00437 f + 1)
    assert erb_n(1000) == pytest.approx(24.7 * 5.37)
    # Eq. 6: widening with hearing loss, 50 dB HL doubles the width
    assert erb_width(1000, 50) == pytest.approx(2 * erb_n(1000))
    assert erb_width(1000, -10) == erb_n(1000)


@pytest.mark.parametrize("ft", [1000, 3000, 6000, 8000, 12000])
@pytest.mark.parametrize("r", [0.0, 0.25, -0.25])
def test_enclosing_alignment(ft, r):
    plan = plan_tones(ft, method="enclosing", overlap=r, tinnitus_overlap=r)
    assert len(plan.tones) == 4
    f = plan.frequencies
    assert f == sorted(f)
    assert f[1] < ft < f[2]
    # neighbour overlaps equal the requested value
    for ov in plan.neighbour_overlaps()[0::2]:      # pairs (1,2) and (3,4)
        assert ov == pytest.approx(r, abs=1e-6)
    # tones 2 and 3 aligned to the tinnitus band with the requested overlap
    assert rd_erb(plan.tones[1], plan.tinnitus) == pytest.approx(r, abs=1e-6)
    assert rd_erb(plan.tinnitus, plan.tones[2]) == pytest.approx(r, abs=1e-6)


def test_enclosing_touching_edges_symmetry():
    plan = plan_tones(6000, method="enclosing")
    t = plan.tinnitus
    assert plan.tones[1].b == pytest.approx(t.a)
    assert plan.tones[2].a == pytest.approx(t.b)
    # nearly symmetric around fT
    assert (plan.tones[1].f + plan.tones[2].f) / 2 == pytest.approx(6000, rel=0.01)


def test_centered_has_five_tones_with_ft_in_middle():
    plan = plan_tones(4000, method="centered", overlap=0.0)
    assert len(plan.tones) == 5
    assert plan.tones[2].f == 4000
    for ov in plan.neighbour_overlaps():
        assert ov == pytest.approx(0.0, abs=1e-6)


def test_original_ratios():
    plan = plan_tones(5000, method="original")
    assert plan.ratios == pytest.approx(list(ORIGINAL_RATIOS))


def test_hearing_loss_widens_spacing():
    normal = plan_tones(6000, method="enclosing")
    loss = plan_tones(6000, lambda f: 40.0, method="enclosing")
    assert loss.tones[3].f - loss.tones[0].f > normal.tones[3].f - normal.tones[0].f
    assert loss.tones[3].f - loss.tones[0].f == pytest.approx(
        (normal.tones[3].f - normal.tones[0].f) * 1.8, rel=0.02)


def test_audiogram_interpolation_log_axis():
    h = interpolate_audiogram({1000: 10, 4000: 30})
    assert h(500) == 10
    assert h(8000) == 30
    assert h(2000) == pytest.approx(20)
    assert interpolate_audiogram({})(3000) == 0


def test_describe_runs():
    text = plan_tones(6000).describe()
    assert "Tinnitus tone" in text and "6000.0" in text
