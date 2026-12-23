import { build } from 'esbuild'
import { readFileSync, writeFileSync } from 'node:fs'
import { createHash } from 'node:crypto'

const files = ['index.html', 'mixer.css', 'mixer.js', 'panel.css', 'panel.js']
const manifest = '../../player/ui2.sha256'
const hash = () =>
  files
    .map((name) => {
      const file = 'common/ui2/' + name
      return (
        createHash('sha256')
          .update(readFileSync('../../' + file))
          .digest('hex') +
        '  ' +
        file +
        '\n'
      )
    })
    .join('')

if (process.argv.includes('--manifest')) {
  writeFileSync(manifest, hash())
} else {
  const license = readFileSync('node_modules/vue/LICENSE', 'utf8').replaceAll(
    '\r',
    '',
  )
  await build({
    entryPoints: ['panel.js'],
    outfile: '../ui2/panel.js',
    external: ['./mixer.js*'],
    bundle: true,
    format: 'esm',
    target: 'es2022',
    minify: true,
    banner: { js: '/*!\n' + license + '*/' },
    define: {
      'process.env.NODE_ENV': '"production"',
      __VUE_OPTIONS_API__: 'false',
      __VUE_PROD_DEVTOOLS__: 'false',
      __VUE_PROD_HYDRATION_MISMATCH_DETAILS__: 'false',
    },
  })
  if (
    process.argv.includes('--check') &&
    readFileSync(manifest, 'utf8') !== hash()
  ) {
    throw Error('Панель не совпадает с манифестом player/ui2.sha256')
  }
}
