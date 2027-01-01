// Read-only Mineflayer recipe discovery. No server, actions, or bot connection.
const fs = require('node:fs')
const registry = require('minecraft-data')('26.1')
const craft = require('mineflayer/lib/plugins/craft')
const trials = JSON.parse(fs.readFileSync(0, 'utf8'))
const options = trials.map(({stock, station}) => {
  const agent = {
    registry,
    inventory: {count: id => stock[registry.items[id]?.name] || 0}
  }
  craft(agent)
  const recipes = []
  for (const id of Object.keys(registry.recipes).map(Number)) {
    const recipe = agent.recipesFor(id, null, 1, station === 'crafting_table')[0]
    if (!recipe) continue
    recipes.push({
      kind: 'craft',
      table: recipe.requiresTable,
      name: registry.items[id].name,
      count: recipe.result.count,
      cost: recipe.delta.filter(d => d.count < 0).map(d => registry.items[d.id].name+'×'+(-d.count))
    })
  }
  return recipes
})
process.stdout.write(JSON.stringify(options))
