import { useTranslation } from 'react-i18next'

export type DogMood = 'barking' | 'idle' | 'sleeping'

// A lying black wolfdog drawn in one rig; the mood class switches pose and animation (see .dog in styles.css).
// Pose groups (*-pose) carry the transitioned resting position, inner groups carry the looping motion.
export function Dog({ mood }: { mood: DogMood }) {
  const { t } = useTranslation()
  return (
    <svg className={`dog is-${mood}`} viewBox='0 0 270 165' role='img' aria-label={t(`dog.${mood}`)}>
      <ellipse className='dog-shadow' cx='130' cy='152' rx='104' ry='7' />

      <g className='dog-tail-pose'>
        <g className='dog-tail-anim'>
          <path d='M60 124 C 42 120, 28 106, 24 88' fill='none' stroke='var(--dog-fur-dark)' strokeWidth='15' strokeLinecap='round' />
        </g>
      </g>

      <g className='dog-body'>
        <path d='M52 128 C 52 98, 82 86, 122 88 C 152 90, 172 100, 174 120 L 174 150 L 64 150 C 55 150, 52 140, 52 128 Z' fill='var(--dog-fur)' />
        <ellipse cx='82' cy='130' rx='30' ry='20' fill='var(--dog-fur-dark)' opacity='0.45' />
        <ellipse cx='102' cy='147' rx='15' ry='5.5' fill='var(--dog-light)' />
      </g>

      <rect x='150' y='133' width='62' height='12' rx='6' fill='var(--dog-fur-dark)' />
      <rect x='148' y='139' width='70' height='12' rx='6' fill='var(--dog-fur)' />
      <ellipse cx='216' cy='145' rx='9' ry='6' fill='var(--dog-light)' />

      <g className='dog-head-pose'>
        <g className='dog-head-anim'>
          <path d='M140 122 C 136 98, 148 80, 168 74 L 188 100 C 180 112, 166 122, 140 126 Z' fill='var(--dog-fur)' />
          {/* far ear peeks out behind the head */}
          <path d='M180 52 C 184 40, 190 31, 197 24 C 201 34, 202 45, 199 56 Z' fill='var(--dog-fur-dark)' />
          {/* near ear: upright and pointed, its base tucked behind the head */}
          <path d='M161 60 C 161 46, 165 33, 170 21 C 180 29, 188 39, 193 50 Z' fill='var(--dog-ear)' />
          <circle cx='180' cy='72' r='28' fill='var(--dog-fur)' />
          <path d='M168 47 C 168 41, 169.5 35, 171.5 30 C 176 34, 180 39, 183 45 C 178 44, 172 45, 168 47 Z' fill='var(--dog-ear-inner)' />
          <path className='dog-mouth' d='M198 90 L 230 86 L 220 104 Z' fill='var(--dog-mouth)' />
          <path className='dog-jaw' d='M198 90 C 210 90, 224 89, 229 87 C 224 95, 210 99, 198 98 Z' fill='var(--dog-light-dark)' />
          {/* long, narrow muzzle with a grey mask */}
          <path d='M198 61 C 214 60, 229 66, 234 76 C 235 85, 223 90, 201 92 C 192 86, 191 68, 198 61 Z' fill='var(--dog-light)' />
          <ellipse cx='230' cy='74' rx='5.5' ry='4.5' fill='var(--dog-ink)' />
          <g className='dog-eye-open'>
            <ellipse cx='190' cy='64' rx='4.6' ry='3.6' fill='var(--dog-eye)' />
            <circle cx='190.4' cy='64' r='2' fill='var(--dog-ink)' />
            <circle cx='191.6' cy='62.8' r='0.9' fill='#fff' />
          </g>
          <path className='dog-eye-closed' d='M184 66 Q 190 71, 196 66' fill='none' stroke='var(--dog-light)' strokeWidth='2.5' strokeLinecap='round' />
        </g>
      </g>

      <g className='dog-woof' fill='none' stroke='var(--bark)' strokeWidth='3.5' strokeLinecap='round'>
        <path d='M236 62 q 6 8 0 16' />
        <path d='M245 55 q 10 14 0 30' />
        <path d='M254 48 q 14 20 0 44' />
      </g>

      <g className='dog-zzz'>
        <text x='214' y='66' fontSize='13'>z</text>
        <text x='226' y='50' fontSize='17'>z</text>
        <text x='239' y='32' fontSize='22'>Z</text>
      </g>
    </svg>
  )
}
