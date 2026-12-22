---@type {eye: [number, number, number], target: [number, number, number], fov_y: number}
local camera = world.read_json("camera.json")
camera.terrain = camera.terrain or {}
camera.terrain.mobile_texture_size = 512
camera.terminal = world.device and world.device.mobile and "2d" or "3d"
world.configure(camera)
local eye, target = camera.eye, camera.target

---@param frame {flight: number} flight runs from 0 to 1
---@param scene {load: fun(self: table, id: string, asset: string), camera: fun(self: table, pose: {eye: [number, number, number], target: [number, number, number], fov_y: number})}
function update(frame, scene)
    scene:load("landscape", "bistro.mesh")
    local t = 1 - frame.flight
    ---@type [number, number, number]
    local position = {0, 0, 0}
    for i = 1, 3 do
        position[i] = eye[i] + (eye[i] - target[i]) * 0.12 * t * t
    end
    scene:camera({eye = position, target = target, fov_y = camera.fov_y})
end
