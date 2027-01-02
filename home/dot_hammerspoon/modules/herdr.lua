-- Herdr 0.1.21 can keep its IPC socket after window.close destroys the UI.
-- Normal red-button closes hide a working window and must preserve it.
local pending
local function check(app)
  if not app or pending or #app:allWindows() ~= 0 then return end
  local pid = app:pid()
  local cli = os.getenv("HOME") .. "/.local/bin/herdr-app"
  pending = hs.task.new(cli, function(_, stdout)
    pending = nil
    local ok, status = pcall(hs.json.decode, stdout)
    if not ok or not status or status.error ~= "the window did not answer" then return end
    local current = hs.application.get("dev.herdr.app")
    if current and current:pid() == pid and #current:allWindows() == 0 then
      current:kill() -- NSRunningApplication terminate request, never forceQuit
    end
  end, {"status"})
  if pending and not pending:start() then pending = nil end
end

-- AX destruction events can be absent. Probe only after a previously
-- observed window disappears, never while a new application starts.
local seen
return hs.timer.doEvery(1, function()
  local app = hs.application.applicationsForBundleID("dev.herdr.app")[1]
  if not app then
    seen = nil
  elseif #app:allWindows() > 0 then
    seen = app:pid()
  elseif seen == app:pid() then
    seen = nil
    check(app)
  end
end)
