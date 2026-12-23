/** Лендинг: hero с винилом + секция возможностей («О нас»). */

import { memo } from 'react';
import { FeaturesSection } from '../components/landing/FeaturesSection';
import { LandingHero } from '../components/landing/LandingHero';

export const LandingPage = memo(function LandingPage() {
  return (
    <>
      <LandingHero />
      <FeaturesSection />
    </>
  );
});
