"""Tests for the atmospheric transmittance helpers of the full Rayleigh correction."""

import numpy as np
import pytest

from pyspectral import atm_transmittance as atm


class TestRayleighOpticalDepth:
    """Test the Rayleigh optical depth of Bodhaine et al. (1999)."""

    @pytest.mark.parametrize("wavelength", [0.40, 0.45, 0.50, 0.55, 0.60, 0.70, 0.80])
    def test_agrees_with_hansen_and_travis(self, wavelength):
        """Test the fit (eq. 30) against the independent formula of Hansen and Travis (1974)."""
        hansen_travis = 0.008569 * wavelength**-4 * (1 + 0.0113 * wavelength**-2 + 0.00013 * wavelength**-4)
        np.testing.assert_allclose(atm.rayleigh_optical_depth(wavelength), hansen_travis, rtol=5e-3)

    def test_value_at_550_nm(self):
        """Test the value of the fit at 0.55 micrometers."""
        np.testing.assert_allclose(atm.rayleigh_optical_depth(0.55), 0.0971, atol=5e-5)

    def test_works_on_arrays_and_keeps_dtype(self):
        """Test that arrays of wavelengths are accepted."""
        res = atm.rayleigh_optical_depth(np.array([0.45, 0.55, 0.65], dtype=np.float32))
        assert res.dtype == np.float32
        assert (np.diff(res) < 0).all()


class TestBandAverage:
    """Test the integration of a spectral quantity over a band."""

    def test_delta_like_response_gives_the_value_at_its_wavelength(self):
        """Test that a very narrow band gives the spectral value."""
        wavelength = np.array([0.5499, 0.55, 0.5501])
        response = np.array([0., 1., 0.])
        res = atm.band_average(atm.rayleigh_optical_depth(wavelength), wavelength, response)
        np.testing.assert_allclose(res, atm.rayleigh_optical_depth(0.55), rtol=1e-12)

    def test_constant_is_unchanged(self):
        """Test that the average of a constant is the constant, whatever the weights."""
        wavelength = np.linspace(0.5, 0.6, 11)
        response = np.exp(-((wavelength - 0.55) / 0.02) ** 2)
        weight = np.linspace(2., 1., 11)
        np.testing.assert_allclose(atm.band_average(np.full(11, 3.), wavelength, response, weight), 3.)

    def test_weight_shifts_the_average(self):
        """Test that the spectral weight (the solar irradiance) is taken into account."""
        wavelength = np.linspace(0.5, 0.6, 101)
        response = np.ones(101)
        plain = atm.band_average(wavelength, wavelength, response)
        blue_weighted = atm.band_average(wavelength, wavelength, response, np.linspace(2., 1., 101))
        np.testing.assert_allclose(plain, 0.55)
        assert blue_weighted < plain

    def test_uneven_wavelength_steps(self):
        """Test that it is an integral over wavelength and not a mean over the samples."""
        wavelength = np.array([0.5, 0.501, 0.502, 0.6])
        res = atm.band_average(wavelength, wavelength, np.ones(4))
        np.testing.assert_allclose(res, 0.55)

    def test_band_rayleigh_optical_depth_of_a_wide_band(self):
        """Test that the band optical depth is larger than the one at the centre, as it rises steeply to the blue."""
        wavelength = np.linspace(0.45, 0.65, 201)
        response = np.ones(201)
        res = atm.band_rayleigh_optical_depth(wavelength, response)
        centre = atm.rayleigh_optical_depth(0.55)
        assert centre < res < 1.15 * centre
