Atmospheric correction in the visible spectrum
-----------------------------------------------

.. figure:: _static/truecolor_composite_20170518_nrk_reception_cropped_thumb.png
   :align: left


In particular at the shorter wavelengths around :math:`400-600 nm`, which
include the region used e.g. for ocean color products or true color imagery, in
particular the Rayleigh scattering due to atmospheric molecules or atoms, and
Mie scattering and absorption of aerosols, becomes significant.  As this
atmospheric scattering and absorption is obscuring the retrieval of surface
parameters and since it is strongly dependent on observation geometry, it is
custom to try to correct or subtract this unwanted signal from the data before
performing the geophysical retrieval or generating useful and nice looking
imagery.

In order to correct for this atmospheric effect we have simulated the solar
reflectance under various sun-satellite viewing conditions for a set of
different standard atmospheres, assuming a black surface, using a radiative
transfer model. For a given atmosphere the reflectance is dependent on wavelength,
solar-zenith angle, satellite zenith angle, and the relative sun-satellite
azimuth difference angle:

.. math::

    \sigma = \sigma({\theta}_0, \theta, \phi, \lambda)


The relative sun-satellite azimuth difference angle is defined as illustrated
in the figure below:

.. figure:: _static/sun-satellite-viewing.png
   :alt: Definition of the sun-satellite viewing geometry
   :scale: 70%
   :align: center

The method is described in detail in a `scientific paper`_.

To apply the atmospheric correction for a given satellite sensor band, the
procedure involves the following three steps:

 * Find the effective wavelength of the band
 * Derive the atmospheric absorption and scattering contribution
 * Subtract that from the observations

As the Rayleigh scattering, which is the dominating part we are correcting for
under normal situations (when there is no excessive pollution or aerosols in
the line of sight) is proportional to :math:`\frac{1}{{\lambda}^4}` the
effective wavelength is derived by convolution of the spectral response with
:math:`\frac{1}{{\lambda}^4}`.

To get the atmospheric contribution for an arbitrary band, first the
solar zenith, satellite zenith and the sun-satellite azimuth difference angles
should be loaded.

For the VIIRS M2 band the interface looks like this:

  >>> from pyspectral.rayleigh import Rayleigh
  >>> viirs = Rayleigh('Suomi-NPP', 'viirs')
  >>> import numpy as np
  >>> sunz = np.array([[32., 40.], [31., 41.]])
  >>> satz = np.array([[45., 20.], [46., 21.]])
  >>> ssadiff = np.array([[110, 170], [120, 180]])
  >>> refl_cor_m2 = viirs.get_reflectance(sunz, satz, ssadiff, 'M2')
  >>> print(refl_cor_m2)
  [[ 10.45746088   9.69434733]
   [ 10.35336108   9.74561515]]

This Rayleigh (including Mie scattering and aborption by aerosols) contribution
should then of course be subtracted from the data.
Optionally the red band can be provided as the fifth argument, which will
provide a more gentle scaling in cases of high reflectances (above 20%):

  >>> redband =  np.array([[23., 19.], [24., 18.]])
  >>> refl_cor_m2 = viirs.get_reflectance(sunz, satz, ssadiff, 'M2', redband)
  >>> print(refl_cor_m2)
  [[ 10.06530609   9.69434733]
   [  9.83569303   9.74561515]]

In case you want to bypass the reading of the sensor response functions or you have
a sensor for which there are no RSR data available in PySpectral it is still possible
to derive an atmospheric correction for that band. All that is needed is the effective
wavelength of the band, given in micrometers (:math:`\mu m`). This wavelength is
normally calculated by PySpectral from the RSR data when passing the name of the band
as above.

  >>> from pyspectral.rayleigh import Rayleigh
  >>> viirs = Rayleigh('UFO', 'ufo')
  >>> import numpy as np
  >>> sunz = np.array([[32., 40.], [31., 41.]])
  >>> satz = np.array([[45., 20.], [46., 21.]])
  >>> ssadiff = np.array([[110, 170], [120, 180]])
  >>> refl_cor_m2 = viirs.get_reflectance(sunz, satz, ssadiff, 0.45, redband)
  [[ 9.55453743  9.20336915]
   [ 9.33705413  9.25222498]]

You may choose any name for the platform and sensor as you like, as long as
it does not match a platform/sensor pair for which RSR data exist in PySpectral.

At the moment we have done simulations for a set of standard atmospheres in two
different configurations, one only considering Rayleigh scattering, and one also
accounting for Aerosols. On default we use the simulations with the marine-clean
aerosol distribution and the US-standard atmosphere, but it is possible to specify
if you want another setup, e.g.:

  >>> from pyspectral.rayleigh import Rayleigh
  >>> viirs = Rayleigh('Suomi-NPP', 'viirs', atmosphere='midlatitude summer', rural_aerosol=True)
  >>> refl_cor_m2 = viirs.get_reflectance(sunz, satz, ssadiff, 'M2', redband)
  [[ 10.01281363   9.65488615]
   [  9.78070046   9.70335278]]

At high solar zenith angles the assumptions used in the simulations begin to break
down, which can lead to unrealistic correction values. In particular, for true color
imagery this often results in the red channel being too bright compared to the
green and / or blue channels.
We have implemented an optional scaling method to minimise this overcorrection at
high solar zeniths, `reduce_rayleigh`:

  >>> from pyspectral.rayleigh import Rayleigh
  >>> import numpy as np
  >>> viirs = Rayleigh('Suomi-NPP', 'viirs', atmosphere='midlatitude summer', rural_aerosol=True)
  >>> sunz = np.array([[32., 40.], [80., 88.]])
  >>> satz = np.array([[45., 20.], [46., 21.]])
  >>> ssadiff = np.array([[110, 170], [120, 180]])
  >>> refl_cor_m2 = viirs.get_reflectance(sunz, satz, ssadiff, 0.45, redband)
  [[ 10.40291763 9.654881]
   [ 30.9275331  39.41288558]]
  >>> reduced_refl_cor_m2 = viirs.reduce_rayleigh_highzenith(sunz, refl_cor_m2, 70., 90., 1.)
  [[ 10.40291763 9.654881],
   [ 15.46376655 3.94128856]]

These reduced atmospheric correction (primarily due to increased Rayleigh
scattering in the clear atmosphere) values can then be used to correct the
original satellite reflectance data to produce more visually pleasing imagery,
also at low sun elevations. Due to the nature of this reduction method they
should not be used for any scientific analysis.

Low sun and the terminator: the un-normalised path reflectance
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

What :meth:`~pyspectral.rayleigh.Rayleigh.get_reflectance` returns is the
atmospheric path radiance :math:`L` expressed as a reflectance normalised with
the plane-parallel air mass, that is with the cosine of the sun zenith angle:

.. math::

    \sigma = \frac{\pi L}{E_0 \cos{\theta}_0}

This is what to subtract from observations that were normalised in the same
way. It is however singular at the terminator: the path radiance does not
vanish when the sun reaches the horizon, but the cosine does. Imagery reaching
the terminator is therefore usually normalised with an air mass that stays
finite at the horizon instead (for instance that of Li and Shibata, 2006), and
subtracting a :math:`1/\cos{\theta}_0` normalised path from such data
over-corrects severely.

For this purpose :meth:`~pyspectral.rayleigh.Rayleigh.get_path_reflectance`
returns the path *without* air mass normalisation, in percent:

.. math::

    \sigma_{path} = \frac{\pi L}{E_0} = \sigma \cos{\theta}_0

It is finite and smooth through a sun zenith angle of 90 degrees, and
approaches zero a few degrees beyond. Multiply it with the air mass that the
observations were normalised with before subtracting it. The air mass can also
be passed to the method:

  >>> from pyspectral.rayleigh import Rayleigh
  >>> import numpy as np
  >>> fci = Rayleigh('Meteosat-12', 'fci', aerosol_type='rayleigh_only', atmosphere='us-standard')
  >>> sunz = np.array([85., 89., 90., 91., 95.])
  >>> satz = np.array([40., 40., 40., 40., 40.])
  >>> ssadiff = np.array([90., 90., 90., 90., 90.])
  >>> path = fci.get_path_reflectance(sunz, satz, ssadiff, 'vis_05')
  >>> airmass = my_airmass(sunz)  # the one used to normalise the observations
  >>> refl_cor = fci.get_path_reflectance(sunz, satz, ssadiff, 'vis_05', airmass=airmass)

As for :meth:`~pyspectral.rayleigh.Rayleigh.get_reflectance` the red band can
be given (``redband=``) to relax the correction over bright scenes, and the
result is clipped to the range 0 to 100 percent.

How far this reaches depends on the LUT:

* The default LUTs have zenith *secant* axes, which end at a sun zenith angle of
  87.7 degrees and a satellite zenith angle of 70.5 degrees. Angles beyond are
  clipped to these, so the path reflectance stays at its value at the edge of the
  LUT (and does not go to zero in the night).
* LUTs in the angle format, described below, can go beyond the terminator and
  to large view angles. The expanded ``rayleigh_only`` LUT covers sun zenith
  angles up to 98 degrees and satellite zenith angles up to 89 degrees. Angles
  outside of the LUT's axes are clipped to the range of the axes here too: past
  the last sun zenith angle the path stays at the value of the LUT's last row,
  which is practically zero for a LUT that reaches 98 degrees
  (about :math:`10^{-5}` percent at 550 nm).

Invalid (NaN) angles are treated as zero in both cases, as they always were.

:meth:`~pyspectral.rayleigh.Rayleigh.get_reflectance` works with both formats
and keeps returning a :math:`1/\cos{\theta}_0` normalised path. With a LUT in
the original format its results are unchanged. With a LUT in the angle format
the sun zenith angle is clipped to 88 degrees before the interpolation and the
normalisation, so that the result stays finite; this limit can be changed with
the ``max_sun_zenith`` argument of :class:`~pyspectral.rayleigh.Rayleigh` (it
must be below 90 degrees). Large view angles are used as far as the LUT goes.


The angle format of the LUT files
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The original LUT files hold the :math:`1/\cos{\theta}_0` normalised
reflectance as a function of the *secants* of the zenith angles, on evenly
spaced axes. Neither can describe the terminator: the secant is infinite at 90
degrees and negative beyond. The angle format (``format_version`` 2.0)
therefore stores the un-normalised path on zenith *angle* axes. It is an HDF5
file with these datasets:

====================================  ======================  ==================================================
Dataset                               Shape                   Content
====================================  ======================  ==================================================
``wavelengths``                       (n_wvl,)                Wavelengths in nm, increasing
``sun_zenith_angle``                  (n_sun,)                Sun zenith angles in degrees, strictly increasing,
                                                              the steps need not be even, may exceed 90
``azimuth_difference``                (n_azi,)                Azimuth difference angles in degrees, strictly
                                                              increasing, same convention as the original format
                                                              (the coordinate is 180 degrees minus the
                                                              sun-satellite azimuth difference given to
                                                              ``get_reflectance``)
``satellite_zenith_angle``            (n_sat,)                Satellite zenith angles in degrees, strictly
                                                              increasing, the steps need not be even
``reflectance``                       (n_wvl, n_sun,          Path reflectance :math:`\pi L / E_0` as a fraction
                                      n_azi, n_sat)           (not percent), **not** normalised by any air mass.
                                                              Finite and not negative
====================================  ======================  ==================================================

and these attributes on the file:

``format_version``
    ``"2.0"``
``path_normalization``
    ``"none"``
``source``, ``description``
    Free text on where the data come from and what they are.
``rebuilt_sun_zenith_angles``
    The sun zenith angles of rows that were interpolated from their neighbours
    in the conversion (see below), if any.

The ``reflectance`` dataset carries the ``atmosphere`` attribute and the
``1-axis`` ... ``4-axis`` attributes naming its dimensions. A file is recognised
as being in the angle format by the presence of the ``sun_zenith_angle``
dataset. All datasets have the same floating point type; single precision is
enough.

The path reflectance is interpolated linearly in wavelength, as for the original
format, and then linearly in each of the sun zenith angle, the azimuth difference
and the satellite zenith angle (and no longer in the secants). The values at the
nodes of the LUT are reproduced exactly.

A LUT in the original format is converted with
:func:`pyspectral.rayleigh.convert_lut_to_angle_format`, or with the
``convert_rayleigh_lut.py`` script::

  convert_rayleigh_lut.py -v --angle_decimals 3 rayleigh_lut_us-standard.h5 angle_format/rayleigh_lut_us-standard.h5

The conversion takes the zenith angles as :math:`\arccos(1/\sec)`, which is also
valid for the negative secants that stand for sun zenith angles above 90 degrees,
and the path reflectance as the normalised reflectance divided by the sun zenith
secant. A row whose secant is infinite or larger in magnitude than :math:`10^6`,
that is the row at 90 degrees, can not be converted like this: it is rebuilt by
linear interpolation in sun zenith angle between the neighbouring rows, which is
logged and recorded in the ``rebuilt_sun_zenith_angles`` attribute. Negative path
reflectances are set to zero. ``--angle_decimals`` rounds away the noise in
angles that were stored as single precision secants (4.99999 instead of 5 degrees).

.. note::

    The conversion keeps the nodes of the LUT, and on these the converted LUT
    gives the same results as the original. Between the nodes it does not,
    since the interpolation is then linear in angle instead of in secant. This
    matters for the original LUTs, whose evenly spaced secants are far apart in
    angle at high sun (the first step is from 0 to 36.9 degrees): converted
    as they are, their results between the nodes change by up to about 20 percent
    (4 percent RMS). The angle format is meant for LUTs computed on a dense
    angle grid, like the expanded ``rayleigh_only`` LUT (5 degree steps at high
    sun, 1 degree steps towards the horizon).

To use a LUT in the angle format, either give the file to the
:class:`~pyspectral.rayleigh.Rayleigh` class:

  >>> fci = Rayleigh('Meteosat-12', 'fci', lut_filename='/path/to/rayleigh_lut_us-standard.h5')

or configure it in the ``pyspectral.yaml`` file, for an aerosol type and an
atmosphere:

.. code-block:: yaml

    rayleigh_lut_files:
      rayleigh_only:
        us-standard: /path/to/rayleigh_lut_us-standard.h5

No download and no version check is done for such files. For the LUTs that
PySpectral downloads, the version to use can be selected per aerosol type, and
version 2.0.0 of the ``rayleigh_only`` LUTs is the one in the angle format:

.. code-block:: yaml

    rayleigh_lut_versions:
      rayleigh_only: v2.0.0
    # needed as long as that version is not published on zenodo:
    rayleigh_lut_urls:
      rayleigh_only: https://www.example.com/pyspectral_atm_correction_luts_no_aerosol.tgz

Version 2.0.0 is not the default and not published at the time of writing, so
without the ``rayleigh_lut_urls`` option (or a mirror providing
``luts/v2.0.0/pyspectral_atm_correction_luts_no_aerosol.tgz``) selecting it
leads to an error message and no download. The tarball is expected to hold the
``rayleigh_lut_<atmosphere>.h5`` files and a ``PYSPECTRAL_ATM_CORR_LUT_RO``
file containing ``v2.0.0``. The other aerosol types are not affected by these
options.

From the top of the atmosphere to the surface: the full correction
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Subtracting the path reflectance removes the light that the atmosphere
scatters into the view of the satellite, but not what the atmosphere does to
the light that reaches the surface and comes back. The surface is seen through
the atmosphere twice, and that leaves imagery too dark, the more so the shorter
the wavelength, the lower the sun and the lower the ground:

* Rayleigh scattering removes light on the way down and on the way up. In a
  blue band (VIIRS M3, nadir view) the two-way transmittance is 0.78 at a sun
  zenith angle of 66 degrees, and 0.54 at 85 degrees.
* Ozone absorbs in the Chappuis band. In a green band its two-way
  transmittance is about 0.9 at a sun zenith angle of 66 degrees.
* The atmosphere is thinner above high ground, so there is less path
  reflectance to subtract than the LUTs, which are for sea level, tell.

:meth:`~pyspectral.rayleigh.Rayleigh.get_corrected_reflectance` takes these
into account, and returns a surface-like reflectance instead of the correction
to subtract:

  >>> from pyspectral.rayleigh import Rayleigh
  >>> import numpy as np
  >>> viirs = Rayleigh('NOAA-21', 'viirs', aerosol_type='rayleigh_only')
  >>> sunz = np.array([30., 66., 80.])
  >>> satz = np.array([45., 14., 20.])
  >>> ssadiff = np.array([110., 117., 170.])
  >>> refl = np.array([12., 6.6, 9.])   # top of atmosphere, in percent
  >>> red = np.array([8., 4.3, 7.])
  >>> height = np.array([0., 830., 200.])
  >>> viirs.get_corrected_reflectance(refl, sunz, satz, ssadiff, 'M4', surface_height=height, redband=red)
  [10.0726  2.8925  0.4002]
  >>> refl - viirs.get_reflectance(sunz, satz, ssadiff, 'M4', red)
  [8.4579 1.9096 0.2315]

It is opt-in: :meth:`~pyspectral.rayleigh.Rayleigh.get_reflectance` and
:meth:`~pyspectral.rayleigh.Rayleigh.get_path_reflectance` are unchanged.

.. figure:: _static/rayleigh_full_correction_viirs_20261207.jpg
   :alt: True colour images with the path reflectance subtracted, with the full correction, and with crefl
   :align: center

   NOAA-21 VIIRS true colour (M5, M4 and M3) over Corsica, Sardinia and
   Italy on 7 December 2026 at 12:05 UTC, at sun zenith angles of 62 to 71
   degrees and view zenith angles up to 38 degrees, with the same enhancement (Satpy's ``cira_stretch``) in the three
   panels. Left: the path reflectance subtracted with
   :meth:`~pyspectral.rayleigh.Rayleigh.get_reflectance`, as Satpy_'s
   ``rayleigh_corrected`` modifier does. Middle:
   :meth:`~pyspectral.rayleigh.Rayleigh.get_corrected_reflectance` with the
   terrain height of the VIIRS geolocation and 300 Dobson units of ozone.
   Right: NASA's crefl algorithm as implemented in Satpy. Made with the
   default ``rayleigh_only`` LUT (version 1.0.1) from the SDR granules listed
   under `Data of the example`_.

The steps of the correction
+++++++++++++++++++++++++++

The input is the top of atmosphere reflectance :math:`\rho_{TOA}` in percent,
normalised with a sun air mass :math:`m_s`. All the terms are small functions
of :mod:`pyspectral.atm_transmittance`.

1. **Air masses.** :math:`m_s` for the sun and :math:`m_v` for the view. The
   default is the air mass of Li and Shibata (2006), which is within 1 % of
   :math:`1/\cos\theta` up to 70 degrees and stays finite at the horizon:

   .. math::

       m(\cos\theta) = \frac{24.35}{2 \cos\theta + \sqrt{498.5225 \cos^2\theta + 1}}

   with :math:`\cos\theta` clipped to the range 0 to 1, so that it is constant
   (24.35) beyond 90 degrees. The plane-parallel air mass
   :math:`1/\cos\theta` can be chosen with ``airmass="plane"``. The air masses
   can also be given (``sun_airmass``, ``sat_airmass``): do so for the sun air
   mass when the reflectances were normalised with one, so that it is exactly
   the same. :math:`\mu = 1/m` is used in the transmittances below.

2. **Surface pressure.** The pressure at a surface at the height :math:`h`,
   relative to sea level, is :math:`p = e^{-h / 8000 m}`. Unknown heights are
   taken as sea level.

3. **Rayleigh optical depth.** :math:`\tau = \tau_0 p`, where the optical
   depth at sea level :math:`\tau_0` is that of Bodhaine et al. (1999, their
   equation 30, with the wavelength in micrometers):

   .. math::

       \tau_B(\lambda) = 0.0021520 \, \frac{1.0455996 - 341.29061 \lambda^{-2} - 0.90230850 \lambda^2}
                                            {1 + 0.0027059889 \lambda^{-2} - 85.968563 \lambda^2}

   averaged over the band, weighted with its relative spectral response and
   the solar irradiance, so no constants per sensor are needed. For the narrow
   VIIRS bands that is within 0.4 % of the value at the central wavelength. For
   VIIRS on
   NOAA-21 it gives 0.1582 (M3), 0.0937 (M4) and 0.0433 (M5), where crefl has
   0.1618, 0.0974 and 0.0435.

4. **Path reflectance.** The path reflectance of the LUT without air mass
   normalisation (:meth:`~pyspectral.rayleigh.Rayleigh.get_path_reflectance`),
   times :math:`m_s` and :math:`p`.

5. **Ozone.** The two-way transmittance of an ozone column :math:`U` in
   atm-cm (1 atm-cm is 1000 Dobson units, the default is 0.3) is

   .. math::

       t_{gas} = e^{-k_{O_3} U (m_s + m_v)}

   The absorption coefficient :math:`k_{O_3}` is the absorption cross-section
   of ozone times Loschmidt's number (:math:`2.6868 \cdot 10^{19}` molecules
   per :math:`cm^3`), averaged over the band like the optical depth. The
   average matters here, as the absorption varies within a band: it is 1 to
   9 % larger than the value at the effective wavelength of these bands. For
   VIIRS on NOAA-21 it is 0.0222 (M3), 0.0965 (M4) and 0.0450 (M5) per atm-cm;
   crefl has 0.0178, 0.0853 and 0.0433. The cross-sections are those of
   `Serdyuchenko et al. (2014)`_ and `Gorshelev et al. (2014)`_ at 293 K, see
   `The ozone cross-sections`_.

6. **Ozone in the path of the LUT.** The LUTs were computed with libRadtran
   for an atmosphere with ozone, so their path reflectance has the absorption
   by the ozone column :math:`U_{LUT}` of that atmosphere in it. The path is
   brought to the ozone column of the observations:

   .. math::

       \rho_{path} = \rho_{LUT} \, m_s \, p \, e^{k_{O_3} (U_{LUT} - U) (m_s + m_v)}

   so it is unchanged when the two columns are the same. :math:`U_{LUT}` is
   read from the ``ozone_column`` attribute (in Dobson units) of the LUT
   file. The LUT files do not have it at the time of writing, and then 0.380
   atm-cm is assumed (:data:`pyspectral.rayleigh.DEFAULT_LUT_OZONE_COLUMN`):
   the spectral shape of the path of the expanded ``rayleigh_only`` LUT fits
   375 to 385 Dobson units, where the US standard profile has about 345. It
   can be given with ``lut_ozone``.

7. **Gas transmittance.** :math:`x = (\rho_{TOA} - \rho_{path}) / 100 / t_{gas}`

8. **Rayleigh transmittance.** The total (direct and diffuse) transmittance of
   6S and crefl (Vermote et al., 1997), for the way down and the way up:

   .. math::

       T(\tau, \mu) = \frac{(2/3 + \mu) + (2/3 - \mu) e^{-\tau / \mu}}{4/3 + \tau}
       \qquad x \leftarrow \frac{x}{T(\tau, \mu_s) T(\tau, \mu_v)}

9. **Spherical albedo.** Light reflected by the surface is partly scattered
   back to it by the atmosphere. With the spherical albedo of 6S and crefl
   (``csalbr``):

   .. math::

       S(\tau) = \frac{3\tau - E_3(\tau) (4 + 2\tau) + 2 e^{-\tau}}{4 + 3\tau}
       \qquad x \leftarrow \frac{x}{1 + x S(\tau)}

   where the exponential integral :math:`E_3(\tau) = (e^{-\tau} (1 - \tau) +
   \tau^2 E_1(\tau)) / 2` is from the polynomial approximation of :math:`E_1`
   that crefl uses.

10. The corrected reflectance in percent is :math:`\rho = 100 x`.

11. **Bright scenes.** If a red band is given (``redband``, normalised like the
    reflectances), the correction is faded out over bright scenes, with the
    rule that :meth:`~pyspectral.rayleigh.Rayleigh.get_reflectance` has for its
    ``redband``: with :math:`w` going from 1 at 20 % to 0 at 100 % in the red
    band, the result is :math:`w \rho + (1 - w) \rho_{TOA}`.

Each of the terms can be switched off: ``transmittance=False`` (step 8),
``ozone_correction=False`` (steps 5 to 7), ``elevation=False`` (step 2),
``spherical_albedo=False`` (step 9), and no ``redband`` (step 11). With all of
them off the result is the reflectance minus the path reflectance, and with
``airmass="plane"`` it is then identical to subtracting what
:meth:`~pyspectral.rayleigh.Rayleigh.get_reflectance` returns, including its
limits at low sun:

  >>> only_path = dict(transmittance=False, ozone_correction=False, elevation=False, spherical_albedo=False)
  >>> viirs.get_corrected_reflectance(refl, sunz, satz, ssadiff, 'M4', airmass="plane", redband=red, **only_path)
  [8.4579 1.9096 0.2315]

``return_path=True`` returns the path reflectance of step 6 as well, for
example to blend the correction out towards the terminator. The band optical
depth and ozone absorption coefficient are available from
:meth:`~pyspectral.rayleigh.Rayleigh.get_rayleigh_optical_depth` and
:meth:`~pyspectral.rayleigh.Rayleigh.get_ozone_absorption_coefficient`. A
wavelength in micrometers can be given instead of a band name, as elsewhere,
and the spectral values at that wavelength are then used. Outside of the
wavelength range of the LUT (400 to 800 nm) there is no path reflectance to
subtract, but the other terms still apply.

What is not corrected: aerosols (also not with a LUT for an aerosol type, since
the transmittance and the spherical albedo are those of the molecules only),
and absorption by water vapour and other gases. The result is therefore too
bright in hazy air and at large view angles, compared to a surface reflectance
product that corrects for aerosols.

Comparison with crefl and NOAA's surface reflectance
++++++++++++++++++++++++++++++++++++++++++++++++++++

For the scene of the figure above, the medians over cloud free pixels of some
regions are, in percent for the bands M5 / M4 / M3:

=================  ==========  ===========  ==================  ==================  ==================  ==================
Region             Sun zenith  View zenith  Path subtracted     Full correction     crefl               NOAA surface refl.
=================  ==========  ===========  ==================  ==================  ==================  ==================
Corsica (830 m)    66          14           2.0 / 1.9 / 0.5     2.4 / 2.8 / 1.6     2.6 / 3.0 / 2.0     2.0 / 2.4 / 1.1
Sardinia (470 m)   64          19           3.1 / 3.1 / 1.1     3.5 / 4.2 / 2.0     3.7 / 4.4 / 2.4     3.4 / 4.2 / 2.0
Po valley (40 m)   69          2            6.8 / 6.0 / 4.5     7.6 / 7.7 / 5.9     7.7 / 7.7 / 6.2     6.0 / 6.0 / 3.4
Apulia (180 m)     66          25           7.9 / 7.3 / 6.0     8.9 / 9.4 / 8.0     8.9 / 8.9 / 7.4     7.0 / 7.0 / 4.2
Spain (800 m)      62          63           9.1 / 7.0 / 4.6     10.7 / 10.0 / 7.9   10.9 / 9.8 / 7.8    9.6 / 8.2 / 5.8
Tyrrhenian Sea     65          6            1.5 / 2.0 / 2.8     1.6 / 2.3 / 3.6     1.7 / 2.4 / 3.9     0.8 / 1.4 / 2.5
=================  ==========  ===========  ==================  ==================  ==================  ==================

Here the reflectances of the SDR, which are normalised with
:math:`1/\cos\theta_0`, were normalised with the air mass of Li and Shibata
instead for the full correction (a difference of 0.5 % at these sun zenith
angles), with 0.3 atm-cm of ozone and the terrain height of the VIIRS
geolocation. crefl is ``satpy.modifiers._crefl_utils`` with the same heights
and its own 0.285 atm-cm of ozone. NOAA's surface reflectance is the
operational VIIRS product, which also corrects for aerosols and is therefore
lower, most of all in hazy air (the Po valley).

The full correction is within 0.2 % in reflectance of crefl in the red band.
In the green and the blue band it differs more at small view angles: it is 0.2
to 0.5 % lower than crefl west of the satellite track (Corsica, Sardinia, the
sea), and up to 0.5 % (green) and 0.7 % (blue) higher east of it (Apulia).
That difference is in the path reflectance of the default LUT, not in the terms
described here: the LUT has no node between view zenith angles of 0 and 36.9
degrees, and since the path does not depend on the azimuth at nadir, the linear
interpolation in the secant leaves too little of its azimuth dependence in
between. Against crefl's own Rayleigh path for the blue band at a sun zenith
angle of 66 degrees, the path of the LUT (with the ozone absorption taken out)
is within 1 to 5 % at the nodes at 0 and 36.9 degrees, but goes from 9 % lower
to 11 % higher with the azimuth at view zenith angles of 14 and 25 degrees. A
LUT with a dense angle grid, like the expanded ``rayleigh_only`` LUT in `The
angle format of the LUT files`_, should not have that problem; it was not
available for this comparison.

With the path reflectance taken out of the comparison (a LUT made to hold
crefl's path), the other terms give the corrected reflectances of crefl within
0.3 % (M5), 1.2 % (M4) and 0.5 % (M3) of their value at a sun zenith angle of
60 degrees; that is a test in the test suite.

.. _`Data of the example`:

The data of the example are public, on NOAA's Open Data Dissemination bucket
for NOAA-21. Reflectances (``Reflectance`` in the M3, M4 and M5 SDR files),
angles and terrain height (GMTCO files) of the four granules starting at
12:04:15, 12:05:41, 12:07:07 and 12:08:31 UTC:

* `SVM03_j02_d20261207_t1204157_e1205404_b21114_c20261207122613955000_oebc_ops.h5 <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS-M3-SDR/2026/12/07/SVM03_j02_d20261207_t1204157_e1205404_b21114_c20261207122613955000_oebc_ops.h5>`__
* `SVM03_j02_d20261207_t1205416_e1207063_b21114_c20261207122703802000_oebc_ops.h5 <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS-M3-SDR/2026/12/07/SVM03_j02_d20261207_t1205416_e1207063_b21114_c20261207122703802000_oebc_ops.h5>`__
* `SVM03_j02_d20261207_t1207075_e1208304_b21114_c20261207122655920000_oebc_ops.h5 <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS-M3-SDR/2026/12/07/SVM03_j02_d20261207_t1207075_e1208304_b21114_c20261207122655920000_oebc_ops.h5>`__
* `SVM03_j02_d20261207_t1208317_e1209563_b21114_c20261207122710063000_oebc_ops.h5 <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS-M3-SDR/2026/12/07/SVM03_j02_d20261207_t1208317_e1209563_b21114_c20261207122710063000_oebc_ops.h5>`__
* `SVM04_j02_d20261207_t1204157_e1205404_b21114_c20261207122615338000_oebc_ops.h5 <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS-M4-SDR/2026/12/07/SVM04_j02_d20261207_t1204157_e1205404_b21114_c20261207122615338000_oebc_ops.h5>`__
* `SVM04_j02_d20261207_t1205416_e1207063_b21114_c20261207122705153000_oebc_ops.h5 <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS-M4-SDR/2026/12/07/SVM04_j02_d20261207_t1205416_e1207063_b21114_c20261207122705153000_oebc_ops.h5>`__
* `SVM04_j02_d20261207_t1207075_e1208304_b21114_c20261207122657321000_oebc_ops.h5 <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS-M4-SDR/2026/12/07/SVM04_j02_d20261207_t1207075_e1208304_b21114_c20261207122657321000_oebc_ops.h5>`__
* `SVM04_j02_d20261207_t1208317_e1209563_b21114_c20261207122711451000_oebc_ops.h5 <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS-M4-SDR/2026/12/07/SVM04_j02_d20261207_t1208317_e1209563_b21114_c20261207122711451000_oebc_ops.h5>`__
* `SVM05_j02_d20261207_t1204157_e1205404_b21114_c20261207122616909000_oebc_ops.h5 <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS-M5-SDR/2026/12/07/SVM05_j02_d20261207_t1204157_e1205404_b21114_c20261207122616909000_oebc_ops.h5>`__
* `SVM05_j02_d20261207_t1205416_e1207063_b21114_c20261207122706377000_oebc_ops.h5 <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS-M5-SDR/2026/12/07/SVM05_j02_d20261207_t1205416_e1207063_b21114_c20261207122706377000_oebc_ops.h5>`__
* `SVM05_j02_d20261207_t1207075_e1208304_b21114_c20261207122658567000_oebc_ops.h5 <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS-M5-SDR/2026/12/07/SVM05_j02_d20261207_t1207075_e1208304_b21114_c20261207122658567000_oebc_ops.h5>`__
* `SVM05_j02_d20261207_t1208317_e1209563_b21114_c20261207122713020000_oebc_ops.h5 <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS-M5-SDR/2026/12/07/SVM05_j02_d20261207_t1208317_e1209563_b21114_c20261207122713020000_oebc_ops.h5>`__
* `GMTCO_j02_d20261207_t1204157_e1205404_b21114_c20261207122405783000_oebc_ops.h5 <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS-MOD-GEO-TC/2026/12/07/GMTCO_j02_d20261207_t1204157_e1205404_b21114_c20261207122405783000_oebc_ops.h5>`__
* `GMTCO_j02_d20261207_t1205416_e1207063_b21114_c20261207122456594000_oebc_ops.h5 <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS-MOD-GEO-TC/2026/12/07/GMTCO_j02_d20261207_t1205416_e1207063_b21114_c20261207122456594000_oebc_ops.h5>`__
* `GMTCO_j02_d20261207_t1207075_e1208304_b21114_c20261207122456359000_oebc_ops.h5 <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS-MOD-GEO-TC/2026/12/07/GMTCO_j02_d20261207_t1207075_e1208304_b21114_c20261207122456359000_oebc_ops.h5>`__
* `GMTCO_j02_d20261207_t1208317_e1209563_b21114_c20261207122456521000_oebc_ops.h5 <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS-MOD-GEO-TC/2026/12/07/GMTCO_j02_d20261207_t1208317_e1209563_b21114_c20261207122456521000_oebc_ops.h5>`__

and for the comparison the surface reflectance product of the first three:

* `SurfRefl_v1r3_n21_s202612071204157_e202612071205404_c202612071242430.nc <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS_SurfaceReflectance_EDR/2026/12/07/SurfRefl_v1r3_n21_s202612071204157_e202612071205404_c202612071242430.nc>`__
* `SurfRefl_v1r3_n21_s202612071205416_e202612071207063_c202612071245360.nc <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS_SurfaceReflectance_EDR/2026/12/07/SurfRefl_v1r3_n21_s202612071205416_e202612071207063_c202612071245360.nc>`__
* `SurfRefl_v1r3_n21_s202612071207075_e202612071208304_c202612071245400.nc <https://noaa-nesdis-n21-pds.s3.amazonaws.com/VIIRS_SurfaceReflectance_EDR/2026/12/07/SurfRefl_v1r3_n21_s202612071207075_e202612071208304_c202612071245400.nc>`__

The ozone cross-sections
++++++++++++++++++++++++

The file ``pyspectral/data/o3_absorption_cross_section_293K.dat`` has the
absorption cross-sections of ozone at 293 K from 400 to 900 nm in steps of 1 nm
(vacuum wavelengths), in :math:`cm^2` per molecule. It was reduced, by averaging
over 1 nm, from the high resolution laboratory spectra of the Molecular
Spectroscopy Lab of the Institute of Environmental Physics of the University of
Bremen (`IUP Bremen ozone cross-sections`_, file
``serdyuchenkogorshelev5digits.dat`` of 2012), which are described in
`Gorshelev et al. (2014)`_ and `Serdyuchenko et al. (2014)`_. Both papers are
published under the Creative Commons Attribution 3.0 License. The web page of
the data states no licence of its own; it asks to be contacted in case of
questions. Wavelengths outside of the table get no ozone absorption.

The cross-sections in the Chappuis band depend little on temperature: with
those at 223 K, closer to the temperature of the ozone layer, the coefficients
of the VIIRS bands would be 4 % lower in the blue (M3), 0.2 % lower in the
green (M4) and 3 % lower in the red (M5).

Open questions
++++++++++++++

* The ozone column of the atmospheres of the LUTs is not recorded in the LUT
  files. The 0.380 atm-cm assumed here is from a fit and should be replaced by
  the ``ozone_column`` attribute in the files, from the libRadtran setup that
  was used.
* The licence of the ozone cross-section data is not stated by its source, see
  above.

References
++++++++++

* Bodhaine, B. A., Wood, N. B., Dutton, E. G. and Slusser, J. R. (1999): On
  Rayleigh optical depth calculations. J. Atmos. Oceanic Technol., 16,
  1854-1861.
* Li, J. and Shibata, K. (2006): On the effective solar pathlength. J. Atmos.
  Sci., 63, 1365-1373.
* Vermote, E. F., Tanré, D., Deuzé, J. L., Herman, M. and Morcrette, J.-J.
  (1997): Second simulation of the satellite signal in the solar spectrum, 6S:
  an overview. IEEE Trans. Geosci. Remote Sens., 35, 675-686.
* crefl, the corrected reflectance algorithm of the MODIS Rapid Response
  project (NASA), version 1.7.1, as implemented in ``satpy.modifiers._crefl_utils``.
* Gorshelev, V., Serdyuchenko, A., Weber, M., Chehade, W. and Burrows, J. P.
  (2014): High spectral resolution ozone absorption cross-sections - Part 1:
  Measurements, data analysis and comparison with previous measurements around
  293 K. Atmos. Meas. Tech., 7, 609-624.
* Serdyuchenko, A., Gorshelev, V., Weber, M., Chehade, W. and Burrows, J. P.
  (2014): High spectral resolution ozone absorption cross-sections - Part 2:
  Temperature dependence. Atmos. Meas. Tech., 7, 625-636.

.. _`Gorshelev et al. (2014)`: https://doi.org/10.5194/amt-7-609-2014
.. _`Serdyuchenko et al. (2014)`: https://doi.org/10.5194/amt-7-625-2014
.. _`IUP Bremen ozone cross-sections`: https://www.iup.uni-bremen.de/gruppen/molspec/databases/referencespectra/o3spectra2011/index.html

.. _Satpy: http://www.github.com/pytroll/satpy
.. _zenodo: https://doi.org/10.5281/zenodo.1288441
.. _`scientific paper`: https://doi.org/10.3390/rs10040560
