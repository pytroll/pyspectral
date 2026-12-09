"""Tests for the testing utilities in pyspectral.testing."""

import numpy as np
import pytest

from pyspectral.testing import mock_rayleigh, mock_rsr, mock_tb_conversion


@pytest.mark.parametrize("use_tmp_path", [False, True])
def test_tb_conversion(tmp_path, use_tmp_path):
    """Test basic Calculator mocking and path being provided or not."""
    from pyspectral.near_infrared_reflectance import Calculator

    tp = tmp_path if use_tmp_path else None
    with mock_tb_conversion(tb2rad_dir=tp, central_wavelengths={"20": 3.75}):
        refl37 = Calculator("EOS-Aqua", "modis", "20")
        expected = 2.001793e-08  # unit = "m" (meter)
        np.testing.assert_allclose(refl37.rsr_integral, expected)


@pytest.mark.parametrize("use_tmp_path", [False, True])
def test_rsr(tmp_path, use_tmp_path):
    """Test basic RSR mocking and path being provided or not."""
    from pyspectral.rsr_reader import RelativeSpectralResponse

    tp = tmp_path if use_tmp_path else None
    with mock_rsr(rsr_dir=tp):
        test_rsr = RelativeSpectralResponse("EOS-Aqua", "modis")
        test_rsr.convert()


@pytest.mark.parametrize("use_tmp_path", [False, True])
def test_rayleigh(tmp_path, use_tmp_path):
    """Test basic Rayleigh mocking and path being provided or not."""
    from pyspectral.rayleigh import Rayleigh

    tp = tmp_path if use_tmp_path else None
    dtype = np.float32
    sun_zenith = np.array([67.0, 32.0], dtype=dtype)
    sat_zenith = np.array([45.0, 18.0], dtype=dtype)
    azidiff = np.array([150.0, 110.0], dtype=dtype)
    redband_refl = np.array([14.0, 5.0], dtype=dtype)
    with mock_rayleigh(rayleigh_dir=tp):
        rayl = Rayleigh("NOAA-20", "VIIRS", atmosphere="midlatitude summer")
        rayl.get_reflectance(sun_zenith, sat_zenith, azidiff, "I01", redband_refl)


def test_rayleigh_with_angle_format_lut(tmp_path):
    """Test mocking the rayleigh LUTs with a LUT in the angle format, reaching beyond the terminator."""
    from pyspectral.rayleigh import Rayleigh, lut_has_angle_axes

    sun_zenith = np.array([0.0, 60.0, 89.0, 91.0, 98.0])
    lut_data = {
        "wavelengths": np.array([400.0, 800.0]),
        "sun_zenith_angle": sun_zenith,
        "azimuth_difference": np.array([0.0, 180.0]),
        "satellite_zenith_angle": np.array([0.0, 89.0]),
        "reflectance": np.broadcast_to(((98.0 - sun_zenith) / 980.0)[None, :, None, None], (2, 5, 2, 2)),
    }
    with mock_rayleigh(rayleigh_dir=tmp_path, lut_data=lut_data):
        rayl = Rayleigh("Suomi-NPP", "viirs")
        assert lut_has_angle_axes(rayl.reflectance_lut_filename)
        res = rayl.get_path_reflectance(np.array([60.0, 90.0, 99.0]), np.array([45.0, 88.0, 0.0]),
                                        np.array([10.0, 90.0, 170.0]), 0.6)
    np.testing.assert_allclose(res, [100 * 38.0 / 980.0, 100 * 8.0 / 980.0, 0.0], atol=1e-12)
