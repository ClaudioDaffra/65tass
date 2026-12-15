-- From the project root in WSL/Linux:
-- nvim -u examples/vice9/nvim.lua examples/vice9/main.asm
-- https://neovim.io/doc/user/lsp/
local root = vim.fn.getcwd()
local example = root .. '/examples/vice9'
vim.api.nvim_create_autocmd('BufReadPost', {
  pattern = { example .. '/*.asm', example .. '/*.inc' },
  callback = function(event)
    vim.lsp.start({
      name = '65tass',
      cmd = { 'python3', '-I', root .. '/tools/lsp65.py',
              '--main', example .. '/main.asm' },
      root_dir = example,
    })
    local opts = { buffer = event.buf }
    vim.keymap.set('n', 'gd', vim.lsp.buf.definition, opts)
    vim.keymap.set('n', 'gr', vim.lsp.buf.references, opts)
    vim.bo[event.buf].omnifunc = 'v:lua.vim.lsp.omnifunc'
  end,
})
