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


class TestRayleighTransmittance:
    """Test the total (direct and diffuse) Rayleigh transmittance along one path."""

    @pytest.mark.parametrize("mu", [1., 0.5, 0.1])
    def test_is_one_without_atmosphere(self, mu):
        """Test that nothing is lost when the optical depth goes to zero."""
        np.testing.assert_allclose(atm.rayleigh_transmittance(0., mu), 1., rtol=1e-12)
        np.testing.assert_allclose(atm.rayleigh_transmittance(1e-9, mu), 1., atol=1e-8)

    def test_decreases_with_optical_depth(self):
        """Test that a thicker atmosphere transmits less."""
        res = atm.rayleigh_transmittance(np.array([0.01, 0.05, 0.1, 0.2, 0.4]), 0.6)
        assert (np.diff(res) < 0).all()
        assert ((res > 0) & (res < 1)).all()

    def test_decreases_with_zenith_angle(self):
        """Test that a longer path transmits less."""
        mu = np.cos(np.deg2rad([0., 30., 60., 75., 85.]))
        res = atm.rayleigh_transmittance(0.15, mu)
        assert (np.diff(res) < 0).all()

    def test_known_values(self):
        """Test values in the blue: just below 0.8 for the two paths at 66 degrees sun and nadir view."""
        mus = 1 / atm.li_shibata_airmass(np.cos(np.deg2rad(66.)))
        res = atm.rayleigh_transmittance(0.1617, mus) * atm.rayleigh_transmittance(0.1617, 1.)
        np.testing.assert_allclose(res, 0.78, atol=0.01)
        np.testing.assert_allclose(atm.rayleigh_transmittance(0.1, 0.5),
                                   ((2 / 3 + 0.5) + (2 / 3 - 0.5) * np.exp(-0.2)) / (4 / 3 + 0.1), rtol=1e-12)

    def test_dtype_is_preserved(self):
        """Test that single precision input gives single precision output."""
        res = atm.rayleigh_transmittance(np.float32(0.1), np.array([0.3, 0.9], dtype=np.float32))
        assert res.dtype == np.float32


class TestSphericalAlbedo:
    """Test the spherical albedo of the Rayleigh atmosphere."""

    def test_is_zero_without_atmosphere(self):
        """Test that it vanishes with the optical depth, also at exactly zero."""
        np.testing.assert_allclose(atm.spherical_albedo(1e-8), 0., atol=1e-7)
        assert atm.spherical_albedo(0.) == 0.
        np.testing.assert_array_equal(atm.spherical_albedo(np.array([0., 0.])), [0., 0.])

    def test_matches_crefl(self):
        """Test against the values of csalbr in crefl (satpy.modifiers._crefl_utils._csalbr)."""
        tau = np.array([0.0001, 0.01, 0.05, 0.1, 0.2, 0.4])
        expected = [9.99493354e-05, 9.72403958e-03, 4.51304979e-02, 8.40117947e-02, 1.49761333e-01, 2.51089473e-01]
        np.testing.assert_allclose(atm.spherical_albedo(tau), expected, rtol=1e-7)

    def test_increases_with_optical_depth(self):
        """Test that a thicker atmosphere reflects more back to the surface."""
        res = atm.spherical_albedo(np.linspace(0.001, 0.5, 50))
        assert (np.diff(res) > 0).all()

    def test_dtype_is_preserved(self):
        """Test that single precision input gives single precision output."""
        assert atm.spherical_albedo(np.array([0.05, 0.1], dtype=np.float32)).dtype == np.float32


class TestAirmass:
    """Test the air mass functions."""

    def test_li_shibata_is_close_to_plane_parallel_at_high_sun(self):
        """Test that it is within 1 % of 1 / cos(zenith) up to 70 degrees."""
        cosz = np.cos(np.deg2rad(np.arange(0., 71.)))
        np.testing.assert_allclose(atm.li_shibata_airmass(cosz), 1 / cosz, rtol=0.01)

    def test_li_shibata_is_finite_at_the_horizon(self):
        """Test that it is 24.35 at 90 degrees."""
        np.testing.assert_allclose(atm.li_shibata_airmass(0.), 24.35, rtol=1e-12)

    def test_li_shibata_is_constant_beyond_the_horizon(self):
        """Test that negative cosines are treated like the horizon, and cosines above one like the zenith."""
        res = atm.li_shibata_airmass(np.array([-0.2, -1e-6, 0., 1., 1.5]))
        np.testing.assert_allclose(res[:3], 24.35, rtol=1e-12)
        np.testing.assert_allclose(res[3:], res[3], rtol=1e-12)
        np.testing.assert_allclose(res[3], 1., rtol=2e-3)

    def test_plane_parallel(self):
        """Test the plane-parallel air mass."""
        np.testing.assert_allclose(atm.plane_parallel_airmass(np.array([1., 0.5, 0.25])), [1., 2., 4.])

    @pytest.mark.parametrize("func", ["li_shibata_airmass", "plane_parallel_airmass"])
    def test_dtype_is_preserved(self, func):
        """Test that single precision input gives single precision output."""
        assert getattr(atm, func)(np.array([0.3, 0.9], dtype=np.float32)).dtype == np.float32


class TestPressureRatio:
    """Test the scaling of the atmosphere above an elevated surface."""

    def test_exponential_with_scale_height(self):
        """Test that the ratio is exp(-h / 8000 m)."""
        height = np.array([0., 950., 4000., 8000.])
        np.testing.assert_allclose(atm.pressure_ratio(height), np.exp(-height / 8000.), rtol=1e-12)
        np.testing.assert_allclose(atm.pressure_ratio(8000.), np.exp(-1.))

    def test_invalid_height_is_sea_level(self):
        """Test that a missing height (NaN or None) gives a ratio of one."""
        np.testing.assert_array_equal(atm.pressure_ratio(np.array([np.nan, 0.])), [1., 1.])
        assert atm.pressure_ratio(None) == 1.

    def test_scale_height_can_be_given(self):
        """Test another scale height."""
        np.testing.assert_allclose(atm.pressure_ratio(1000., scale_height=1000.), np.exp(-1.))

    def test_dtype_is_preserved(self):
        """Test that single precision input gives single precision output."""
        assert atm.pressure_ratio(np.array([0., 100.], dtype=np.float32)).dtype == np.float32


class TestOzone:
    """Test the absorption by ozone in the Chappuis band."""

    def test_coefficient_is_largest_in_the_chappuis_band(self):
        """Test that the absorption peaks between 550 and 620 nm."""
        wavelength = np.linspace(0.4, 0.9, 501)
        coeff = atm.ozone_absorption_coefficient(wavelength)
        assert 0.55 <= wavelength[np.argmax(coeff)] <= 0.62
        np.testing.assert_allclose(coeff.max(), 0.137, atol=0.005)

    def test_coefficient_is_near_zero_at_400_nm(self):
        """Test that there is practically no absorption between the Huggins and the Chappuis bands."""
        assert 0 <= atm.ozone_absorption_coefficient(0.4) < 0.001

    @pytest.mark.parametrize(("wavelength", "expected"), [
        # coefficients used by crefl for the MODIS and VIIRS bands at these wavelengths
        (0.469, 0.0074), (0.488, 0.0178), (0.555, 0.0875), (0.645, 0.0715), (0.672, 0.0434),
    ])
    def test_coefficient_is_close_to_crefl(self, wavelength, expected):
        """Test the magnitude against the band coefficients of crefl, in 1 / atm-cm."""
        np.testing.assert_allclose(atm.ozone_absorption_coefficient(wavelength), expected, atol=0.006)

    def test_coefficient_is_zero_outside_of_the_table(self):
        """Test that wavelengths that the table does not cover get no absorption."""
        np.testing.assert_array_equal(atm.ozone_absorption_coefficient(np.array([0.3, 0.399, 0.901, 1.6])), 0.)

    def test_cross_section_table(self):
        """Test the table itself: 400 to 900 nm, in cm2 per molecule."""
        wavelength, cross_section = atm.get_ozone_cross_sections()
        assert wavelength[0] == 0.4
        assert wavelength[-1] == 0.9
        assert (np.diff(wavelength) > 0).all()
        assert ((cross_section > 0) & (cross_section < 6e-21)).all()
        np.testing.assert_allclose(atm.ozone_absorption_coefficient(0.6),
                                   np.interp(0.6, wavelength, cross_section) * 2.6867774e19, rtol=1e-12)

    def test_band_coefficient_of_a_delta_like_response(self):
        """Test that a very narrow band gives the spectral value."""
        wavelength = np.array([0.5549, 0.555, 0.5551])
        res = atm.band_ozone_absorption_coefficient(wavelength, np.array([0., 1., 0.]))
        np.testing.assert_allclose(res, atm.ozone_absorption_coefficient(0.555), rtol=1e-12)

    def test_band_coefficient_is_a_weighted_average(self):
        """Test a wide band against the explicit average."""
        wavelength = np.linspace(0.5, 0.6, 101)
        response = np.exp(-((wavelength - 0.55) / 0.02) ** 2)
        solar = np.linspace(2., 1.8, 101)
        res = atm.band_ozone_absorption_coefficient(wavelength, response, solar)
        expected = atm.band_average(atm.ozone_absorption_coefficient(wavelength), wavelength, response, solar)
        assert res == expected
        assert atm.ozone_absorption_coefficient(0.5) < res < atm.ozone_absorption_coefficient(0.6)

    def test_gas_transmittance_decreases_with_airmass(self):
        """Test that a longer path through the ozone absorbs more."""
        res = atm.gas_transmittance(0.0875, 0.3, np.array([2., 3., 5., 10., 30.]))
        assert (np.diff(res) < 0).all()
        np.testing.assert_allclose(res[0], np.exp(-0.0875 * 0.3 * 2.), rtol=1e-12)

    def test_gas_transmittance_is_one_without_gas(self):
        """Test that no ozone or no absorption leaves the signal alone."""
        assert atm.gas_transmittance(0.0875, 0., 3.) == 1.
        assert atm.gas_transmittance(0., 0.3, 3.) == 1.

    def test_green_transmittance_at_low_sun(self):
        """Test the value in the green at 66 degrees sun zenith angle and nadir view: about 0.92."""
        airmass = atm.li_shibata_airmass(np.cos(np.deg2rad(66.))) + 1
        np.testing.assert_allclose(atm.gas_transmittance(atm.ozone_absorption_coefficient(0.555), 0.3, airmass),
                                   0.92, atol=0.015)
