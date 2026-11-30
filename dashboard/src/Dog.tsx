import { useTranslation } from 'react-i18next'

export type DogMood = 'barking' | 'idle' | 'sleeping'

// A lying dog drawn in one rig; the mood class switches pose and animation (see .dog in styles.css).
// Pose groups (*-pose) carry the transitioned resting position, inner groups carry the looping motion.
export function Dog({ mood }: { mood: DogMood }) {
  const { t } = useTranslation()
  return (
    <svg className={`dog is-${mood}`} viewBox='0 0 270 165' role='img' aria-label={t(`dog.${mood}`)}>
      <ellipse className='dog-shadow' cx='130' cy='152' rx='104' ry='7' />

      <g className='dog-tail-pose'>
        <g className='dog-tail-anim'>
          <path d='M60 124 C 42 120, 28 106, 24 88' fill='none' stroke='var(--dog-fur-dark)' strokeWidth='11' strokeLinecap='round' />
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
          <circle cx='180' cy='72' r='28' fill='var(--dog-fur)' />
          <path d='M166 52 C 150 54, 143 78, 151 99 C 162 97, 171 80, 175 57 Z' fill='var(--dog-ear)' />
          <path className='dog-mouth' d='M198 90 L 228 86 L 220 104 Z' fill='var(--dog-mouth)' />
          <path className='dog-jaw' d='M198 90 C 210 90, 222 89, 226 88 C 222 96, 210 100, 198 98 Z' fill='var(--dog-light-dark)' />
          <path d='M196 64 C 214 62, 228 68, 231 79 C 232 87, 221 92, 199 92 Z' fill='var(--dog-light)' />
          <ellipse cx='229' cy='73' rx='6' ry='5' fill='var(--dog-ink)' />
          <g className='dog-eye-open'>
            <circle cx='190' cy='64' r='4' fill='var(--dog-ink)' />
            <circle cx='191.5' cy='62.5' r='1.3' fill='#fff' />
          </g>
          <path className='dog-eye-closed' d='M184 66 Q 190 71, 196 66' fill='none' stroke='var(--dog-ink)' strokeWidth='2.5' strokeLinecap='round' />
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
